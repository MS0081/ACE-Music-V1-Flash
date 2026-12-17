"""Create/sign a relocatable, offline Apple Silicon M1-Music runtime. No models."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import re
import plistlib

ROOT = Path(__file__).resolve().parents[2]
MACOS_MINIMUM = "26.2"
EXTRAS = ("mlx", "audiocpp", "pytorch", "yue2", "step15", "step10", "sheetsage2")
PROJECT_VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
UV_VERSION = re.search(r'const UV_VERSION: &str = "([^"]+)";', (ROOT / "src/crates/acemusic/src/runtime.rs").read_text()).group(1)
PROBE = """import sys, platform, importlib.metadata as m
import acemusic.engine, numpy, scipy, soundfile, transformers
import mlx.core, mlx_lm, mlx_dspark, torch, diffusers, tiktoken, pypinyin, espeakng_loader
import torchaudio, mir_eval, pretty_midi, mido
from acemusic.cover.sheetsage2_runner import missing_dependencies
assert not missing_dependencies(), missing_dependencies()
assert sys.version_info[:2] == (3, 13) and platform.machine() == 'arm64'
assert m.version('acemusic') == sys.argv[1]
print('Embedded Python', sys.version.split()[0], 'MLX', m.version('mlx'), 'Torch', m.version('torch'), 'Diffusers', m.version('diffusers'))
"""

def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def source_digest(root=ROOT):
    """Hash precisely the business tree and metadata used for the wheel."""
    files = [root / "pyproject.toml", root / "LICENSE"]
    files.extend(p for p in (root / "acemusic").rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    checksum = hashlib.sha256()
    for path in sorted(files):
        checksum.update(path.relative_to(root).as_posix().encode() + b"\0")
        checksum.update(bytes.fromhex(digest(path)))
    return checksum.hexdigest()


def prune_foreign_runtime(python):
    """Remove only known Windows-only templates/binaries from the copied Mac runtime."""
    site = python / "lib/python3.13/site-packages"
    patterns = (
        (site / "pip", {".exe"}),
        (site / "setuptools", {".exe"}),
        (site / "_sounddevice_data/portaudio-binaries", {".dll"}),
        (python / "lib/python3.13/idlelib", {".bat"}),
        (python / "lib/python3.13/ctypes", {".bat"}),
        (python / "lib/python3.13/venv", {".ps1"}),
    )
    removed = []
    for directory, suffixes in patterns:
        for path in directory.rglob("*"):
            if path.is_file() and not path.is_symlink() and path.suffix.lower() in suffixes:
                removed.append(path.relative_to(python).as_posix())
                path.unlink()
    return removed


def verify_macos_minimum(app, files):
    """Never advertise an older OS than the linked Mach-O objects require."""
    with (app / "Contents/Info.plist").open("rb") as stream:
        advertised = plistlib.load(stream)["LSMinimumSystemVersion"]
    if advertised != MACOS_MINIMUM:
        raise SystemExit(f"Expected declared macOS minimum {MACOS_MINIMUM}, got {advertised}")
    verify_macos_files(files, advertised)


def verify_macos_files(files, advertised):
    def version(value):
        parts = tuple(int(part) for part in value.split("."))
        return parts + (0,) * (3 - len(parts))
    highest = version(advertised)
    exceeded = []
    for path in files:
        lines = subprocess.check_output(["/usr/bin/vtool", "-show-build", str(path)], text=True)
        for minimum in re.findall(r"^\s*minos\s+(\d+(?:\.\d+)+)", lines, re.M):
            if version(minimum) > highest:
                exceeded.append((path.name, minimum))
    if exceeded:
        raise SystemExit(f"Mach-O requires newer macOS than {advertised}: {exceeded}")
    print("Native minOS verified against", advertised)


def requirements_content(path):
    return "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#")).strip()

def prepare(stage, uv, update=False):
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise SystemExit("M1 embedded runtime assembly requires macOS arm64")
    uv_version = subprocess.check_output([uv, "--version"], text=True).split()[1]
    if uv_version != UV_VERSION:
        raise SystemExit(f"Use the source-pinned uv {UV_VERSION}")
    env = dict(os.environ, UV_CACHE_DIR=str(ROOT / "target/m1-runtime-cache"), PYTHONDONTWRITEBYTECODE="1",
               MACOSX_DEPLOYMENT_TARGET=MACOS_MINIMUM)
    stage.mkdir(parents=True, exist_ok=True)
    python_root = stage / "python"
    python = python_root / "bin/python3.13"
    site = python_root / "lib/python3.13/site-packages"
    req = stage / "requirements.lock.txt"
    candidate = stage / "requirements.check.txt"
    run(uv, "export", "--frozen", "--no-dev", "--no-emit-project",
        *(part for extra in EXTRAS for part in ("--extra", extra)),
        "--format", "requirements.txt", "--output-file", candidate,
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    info_path = stage / "runtime-info.json"
    pending = stage / "runtime-info.pending.json"
    if python_root.exists():
        try:
            info = json.loads((info_path if info_path.is_file() else pending).read_text()) if info_path.is_file() or pending.is_file() else {}
            if (info.get("macos_minimum") != MACOS_MINIMUM
                    or info.get("arch") != "arm64"
                    or not info.get("python", "").startswith("3.13.")
                    or not python.is_file() or not req.is_file()
                    or python_root.is_symlink() or site.is_symlink()):
                raise SystemExit("Existing stage is incomplete or incompatible; refusing overwrite.")
            changed = (pending.exists() or info.get("app_version") != PROJECT_VERSION
                       or info.get("extras") != list(EXTRAS)
                       or info.get("lock_sha256") != digest(ROOT / "uv.lock")
                       or requirements_content(req) != requirements_content(candidate))
            if changed and not update:
                raise SystemExit("Dependency lock changed; use --update to reconcile the existing stage.")
            verify_macos_files(sorted(p for p in python_root.rglob("*") if mach_o(p)), MACOS_MINIMUM)
            if changed:
                # Resolve and verify wheel availability before invalidating the receipt.
                sync = (uv, "pip", "sync", "--python", python, "--target", site,
                        "--require-hashes", "--only-binary", ":all:", "--link-mode", "copy")
                run(*sync, "--dry-run", candidate, env=env)
                if info_path.exists():
                    info_path.replace(pending)
                run(*sync, candidate, env=env)
                candidate.replace(req)
        finally:
            candidate.unlink(missing_ok=True)
    else:
        candidate.replace(req)
        managed = subprocess.check_output([uv, "python", "find", "3.13"], text=True).strip()
        source = Path(subprocess.check_output([managed, "-I", "-B", "-c", "import os,sys;print(os.path.realpath(sys.base_prefix))"], text=True).strip())
        run("/usr/bin/ditto", source, python_root)
    # Never leave a valid receipt while modifying the runtime.
    if info_path.exists():
        info_path.replace(pending)
    # Re-run the hash-checked install to ensure that reused stages are complete.
    # --target never touches the user's installed interpreter; only copied runtime files.
    site.mkdir(parents=True, exist_ok=True)
    run(uv, "pip", "install", "--python", python, "--target", site, "--require-hashes",
        "--no-deps", "--only-binary", ":all:",
        "--link-mode", "copy", "-r", req, env=env)
    # Package the current source rather than copying a source checkout or a nonportable venv.
    with tempfile.TemporaryDirectory(prefix="m1-wheel-", dir=stage) as temp:
        project = Path(temp) / "project"
        project.mkdir()
        shutil.copytree(ROOT / "acemusic", project / "acemusic", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for filename in ("pyproject.toml", "LICENSE"):
            shutil.copy2(ROOT / filename, project / filename)
        wheel_dir = Path(temp) / "wheel"
        run(uv, "build", "--wheel", "--no-build-isolation", "--python", python,
            "--out-dir", wheel_dir, project, env=env)
        wheel, = wheel_dir.glob("acemusic-*.whl")
        wheel_sha = digest(wheel)
        run(uv, "pip", "install", "--python", python, "--target", site, "--no-deps",
            "--link-mode", "copy", "--reinstall-package", "acemusic", wheel, env=env)
    run(uv, "pip", "check", "--python", python, env=env)
    probe_runtime(python, stage)
    verify_macos_files(sorted(p for p in python_root.rglob("*") if mach_o(p)), MACOS_MINIMUM)
    receipt = stage / "runtime-info.json.tmp"
    receipt.write_text(json.dumps({
        "python": subprocess.check_output([python, "-I", "-B", "-c", "import sys;print('.'.join(map(str,sys.version_info[:3])))"], text=True).strip(),
        "arch": "arm64", "macos_minimum": MACOS_MINIMUM, "extras": list(EXTRAS), "lock_sha256": digest(ROOT / "uv.lock"),
        "wheel_sha256": wheel_sha, "source_sha256": source_digest(),
        "app_version": PROJECT_VERSION,
    }, indent=2) + "\n")
    receipt.replace(info_path)
    pending.unlink(missing_ok=True)
    print("M1 embedded runtime staged:", stage)

def probe_runtime(python, cwd):
    with tempfile.TemporaryDirectory(prefix="m1-runtime-probe-") as temp:
        p = Path(temp)
        env = dict(os.environ, M1_MUSIC_DATA_DIR=temp, XDG_CACHE_HOME=str(p / "cache"),
                   HF_HOME=str(p / "hf"), TORCH_HOME=str(p / "torch"),
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
        run(python, "-I", "-B", "-c", PROBE, PROJECT_VERSION, cwd=cwd, env=env)


def mach_o(path):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as handle:
        magic = handle.read(4)
    return magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe",
                     b"\xfe\xed\xfa\xce", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")

def embed(stage, app):
    if (stage / "runtime-info.pending.json").exists():
        raise SystemExit("Runtime update incomplete; resume prepare --update before embedding")
    info = json.loads((stage / "runtime-info.json").read_text())
    if (info.get("macos_minimum") != MACOS_MINIMUM or info["lock_sha256"] != digest(ROOT / "uv.lock") or info["arch"] != "arm64"
            or not info["python"].startswith("3.13.") or info["app_version"] != PROJECT_VERSION
            or info.get("source_sha256") != source_digest() or info.get("extras") != list(EXTRAS)):
        raise SystemExit("Staged runtime does not match the current source, lock and architecture; prepare it again")
    if os.environ.get("TAURI_SIGNING_PRIVATE_KEY") or os.environ.get("APPLE_SIGNING_IDENTITY", "-") != "-":
        raise SystemExit("Embedded runtime currently supports local ad-hoc candidates only; public signing must run after embedding.")
    target = app / "Contents/Resources/m1-runtime"
    if app.name != "M1-Music.app" or not app.is_dir() or target.exists():
        raise SystemExit("Expected a newly built M1-Music.app without an embedded runtime")
    target.mkdir()
    run("/usr/bin/ditto", stage / "python", target / "python")
    shutil.copy2(stage / "runtime-info.json", target / "runtime-info.json")
    shutil.copy2(ROOT / "src/tools/m1_uninstall.py", target / "m1_uninstall.py")
    removed = prune_foreign_runtime(target / "python")
    print("Removed Windows-only runtime files:", len(removed), flush=True)
    # Sign each actual native object before sealing the outer app. Wheel .so and dylib
    # signatures must remain valid after relocation. This is not public notarization.
    files = sorted(p for p in (target / "python").rglob("*") if mach_o(p))
    verify_macos_minimum(app, files + sorted(p for p in (app / "Contents/MacOS").iterdir() if mach_o(p)))
    print("Signing embedded native objects:", len(files), flush=True)
    for file in files:
        run("/usr/bin/codesign", "--force", "--sign", "-", file, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run("/usr/bin/codesign", "--force", "--sign", "-", "--preserve-metadata=identifier,entitlements,flags", app)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
    probe_runtime(target / "python/bin/python3.13", target)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
    print("Embedded runtime and app signatures verified:", app)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--stage", type=Path, default=ROOT / "target/m1-embedded-runtime")
    p.add_argument("--uv", default="uv")
    p.add_argument("--update", action="store_true", help="Reconcile changed locked dependencies in the existing stage")
    p = sub.add_parser("embed")
    p.add_argument("--stage", type=Path, required=True)
    p.add_argument("--app", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.stage.resolve(), args.uv, args.update)
    else:
        embed(args.stage.resolve(), args.app.resolve())

if __name__ == "__main__":
    main()
