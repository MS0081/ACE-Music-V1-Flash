"""Build the CLI sidecar and Tauri installers from the same checkout.

Developer prerequisites: Rust, the platform's Tauri build dependencies, and
`cargo install tauri-cli --version '^2' --locked`. End users need none of these.
"""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]


ENGINES = {
    "aarch64-apple-darwin": ("metal", "metal-arm64"),
    "x86_64-pc-windows-msvc": ("cpu", "cpu-windows-x64"),
    "x86_64-unknown-linux-gnu": ("cpu", "cpu-linux-x64"),
}


def engine_package(package, output, base_url, target="aarch64-apple-darwin"):
    """Keep discovery offline. Only the signed app chooses the engine URL and digest."""
    server = package / ("audiocpp_server.exe" if "windows" in target else "audiocpp_server")
    with server.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"audio-{ENGINES[target][1]}-{digest}.gz"
    with server.open("rb") as src, archive.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as dst:
            shutil.copyfileobj(src, dst)
    url = f"{base_url.rstrip('/')}/{archive.name}" if base_url else archive.as_uri()
    if base_url == "bundled":
        url = "bundled:engine.gz"
    info = {
        "url": url,
        "size": archive.stat().st_size,
        "binary_size": server.stat().st_size,
        "sha256": digest,
    }
    descriptor = output / "download.json"
    descriptor.write_text(json.dumps(info), encoding="utf-8")
    print(f"Separate audio.cpp engine: {archive}")
    return descriptor


def m1_bundle_plan(target, bundles, no_bundle=False):
    """Tauri creates the app; the M1 packager supplies the mounted volume icon."""
    if no_bundle:
        return None, False
    if "apple-darwin" not in target:
        return bundles, False
    choices = [part.strip() for part in bundles.split(",")] if bundles else ["app", "dmg"]
    if "all" in choices:
        choices = ["app", "dmg"]
    if "dmg" not in choices:
        return bundles, False
    return ",".join(dict.fromkeys(["app", *(part for part in choices if part != "dmg")])), True


def macos_bundle_dir(target, debug):
    manifest = ROOT / "src/desktop/src-tauri/Cargo.toml"
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--format-version", "1", "--no-deps", "--manifest-path", str(manifest)],
        cwd=ROOT / "src/desktop", text=True,
    ))
    return Path(metadata["target_directory"]) / target / ("debug" if debug else "release") / "bundle"


def package_m1_disk_image(target, debug, output_override=None):
    manifest = ROOT / "src/desktop/src-tauri/Cargo.toml"
    bundle = macos_bundle_dir(target, debug)
    app = bundle / "macos/M1-Music.app"
    config = json.loads((manifest.parent / "tauri.conf.json").read_text())
    output = Path(output_override).resolve() if output_override else bundle / "dmg" / f"M1-Music_{config['version']}_{target.split('-', 1)[0]}.dmg"
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/bin/bash", str(ROOT / "src/tools/package_m1_dmg.sh"), str(app), str(output)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", help="Rust target triple; defaults to the build host")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--no-bundle", action="store_true", help="Compile only, without installers")
    parser.add_argument("--cli-binary", type=Path, help="Stage an existing CLI built for this target")
    parser.add_argument("--stage-only", action="store_true", help="Prepare the CLI for desktop tests")
    parser.add_argument("--m1-runtime-dir", type=Path, help="Verified Apple Silicon embedded Python stage from build_m1_runtime.py")
    parser.add_argument("--dmg-output", type=Path, help="Optional distinct path for the new M1 DMG (never overwrites)")
    parser.add_argument("--bundles", help="Comma-separated Tauri formats, e.g. dmg or deb,rpm")
    parser.add_argument("--online-webview", action="store_true", help="Download missing WebView2 on Windows")
    parser.add_argument("--windows-sign-command", help="Command that signs the file given as %%1 (Windows)")
    parser.add_argument("--audiocpp-dir", type=Path, help="Stage the pinned model catalog and a separate engine")
    engine = parser.add_mutually_exclusive_group()
    engine.add_argument("--audiocpp-url", help="HTTPS release directory for this build's engine asset")
    engine.add_argument("--audiocpp-local", action="store_true", help="Local trials only. Read the separate engine on this machine")
    engine.add_argument("--audiocpp-bundled", action="store_true", help="Include the compressed engine for CI trials")
    args = parser.parse_args()
    if os.environ.get("TAURI_SIGNING_PRIVATE_KEY"):
        base = json.loads((ROOT / "src/desktop/src-tauri/tauri.conf.json").read_text())
        if not base["plugins"]["updater"]["pubkey"]:
            parser.error("M1-Music update signing is not configured; do not use the upstream key")
    target = args.target or subprocess.check_output(["rustc", "--print", "host-tuple"], text=True).strip()
    suffix = ".exe" if "windows" in target else ""
    m1_app = target == "aarch64-apple-darwin" and not args.stage_only and not args.no_bundle
    if m1_app and not args.m1_runtime_dir:
        parser.error("M1-Music requires --m1-runtime-dir for an installable app. Prepare it with build_m1_runtime.py.")
    if args.m1_runtime_dir and not m1_app:
        parser.error("--m1-runtime-dir requires a macOS arm64 App bundle")
    if args.m1_runtime_dir and (os.environ.get("TAURI_SIGNING_PRIVATE_KEY") or os.environ.get("APPLE_SIGNING_IDENTITY", "-") != "-"):
        parser.error("Embedded runtime signing currently supports only local ad-hoc test apps; public signing must occur after embedding.")
    binary = args.cli_binary
    if binary is None:
        profile = "debug" if args.debug else "release"
        command = ["cargo", "build", "--locked", "-p", "acemusic", "--target", target]
        if not args.debug:
            command.append("--release")
        subprocess.run(command, cwd=ROOT, check=True)
        metadata = json.loads(
            subprocess.check_output(["cargo", "metadata", "--format-version", "1", "--no-deps"], cwd=ROOT, text=True)
        )
        binary = Path(metadata["target_directory"]) / target / profile / f"acemusic{suffix}"
    sidecar = ROOT / "src/desktop/src-tauri/binaries" / f"acemusic-{target}{suffix}"
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(binary, sidecar)
    if args.stage_only:
        return
    command = ["cargo", "tauri", "build", "--target", target]
    if args.debug:
        command.append("--debug")
    if args.no_bundle:
        command.append("--no-bundle")
    config = {}
    if args.audiocpp_dir:
        package = args.audiocpp_dir.resolve()
        metadata = json.loads((package / "build.json").read_text())
        if (target not in ENGINES or metadata["backend"] != ENGINES[target][0]
                or metadata["revision"] != "97ec89001d49c9b51e4f15d659e5175195c04af7"):
            parser.error("Expected the pinned audio.cpp build for the target platform")
        families = set(metadata["families"].split(","))
        if not {"ace_music", "supertonic", "moss_soundeffect"} <= families:
            parser.error("Missing an audio.cpp Setup model family")
        if args.audiocpp_url:
            url = urlsplit(args.audiocpp_url)
            if url.scheme != "https" or not url.hostname or url.query or url.fragment or url.username:
                parser.error("Use an HTTPS release directory without query, credentials or fragment")
        elif not args.audiocpp_bundled and (not args.audiocpp_local or os.environ.get("TAURI_SIGNING_PRIVATE_KEY")):
            parser.error("Specify --audiocpp-url for distribution or --audiocpp-local for local trials")
        if "apple-darwin" in target:
            server = package / "audiocpp_server"
            subprocess.run(["lipo", str(server), "-verify_arch", "arm64"], check=True)
            subprocess.run(["codesign", "--verify", "--strict", str(server)], check=True)
        output = sidecar.parent.parent / "target" / target / "engine"
        source = "bundled" if args.audiocpp_bundled else args.audiocpp_url
        descriptor = engine_package(package, output, source, target)
        resources = {}
        if args.audiocpp_bundled:
            digest = json.loads(descriptor.read_text())["sha256"]
            archive = output / f"audio-{ENGINES[target][1]}-{digest}.gz"
            resources[str(archive)] = "audiocpp/engine.gz"
        for item in ["build.json", "LICENSE.audio.cpp", "NOTICES.audio.cpp", *(f"model_specs/{f}.json" for f in sorted(families))]:
            if not (package / item).is_file():
                parser.error(f"Missing audio.cpp resource {item}")
            resources[str(package / item)] = f"audiocpp/{item}"
        resources[str(descriptor)] = "audiocpp/download.json"
        config["bundle"] = {"resources": resources}
    elif args.audiocpp_url or args.audiocpp_local or args.audiocpp_bundled:
        parser.error("Specify --audiocpp-dir to prepare the catalog")
    bundles, m1_dmg = m1_bundle_plan(target, args.bundles, args.no_bundle)
    if os.environ.get("TAURI_SIGNING_PRIVATE_KEY"):
        # With the updater's signing key, each installer gets a .sig file and macOS an
        # .app.tar.gz, which write_update_manifest.py lists in the release's latest.json.
        # Without it (forks, pull requests) the installers are built as before.
        config.setdefault("bundle", {})["createUpdaterArtifacts"] = True
        if "apple-darwin" in target and bundles and "app" not in bundles.split(","):
            # macOS updates replace the .app, so it is archived beside the .dmg.
            bundles = "app," + bundles
    if bundles:
        command.extend(["--bundles", bundles])
    windows = {}
    if args.online_webview:
        # Only the CI trial installer overrides the offline distribution default.
        windows["webviewInstallMode"] = {"type": "downloadBootstrapper"}
    if args.windows_sign_command:
        # Tauri runs this for the application, the sidecar and each installer.
        windows["signCommand"] = args.windows_sign_command
    if windows:
        config.setdefault("bundle", {})["windows"] = windows
    if config:
        command.extend(["--config", json.dumps(config)])
    # Pass Cargo's lock requirement through the Tauri CLI to its build invocation.
    command.extend(["--", "--locked"])
    subprocess.run(command, cwd=ROOT / "src/desktop", check=True)
    if args.m1_runtime_dir:
        app = macos_bundle_dir(target, args.debug) / "macos/M1-Music.app"
        subprocess.run([sys.executable, str(ROOT / "src/tools/build_m1_runtime.py"), "embed", "--stage", str(args.m1_runtime_dir.resolve()), "--app", str(app)], check=True)
    if m1_dmg:
        package_m1_disk_image(target, args.debug, args.dmg_output)


if __name__ == "__main__":
    main()
