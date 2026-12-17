"""Inspect the worker environments without importing a GPU framework into the coordinator."""

from copy import copy
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

from ..backend import checkpoint_scheme, converted_drafter, mlx_language_model
from ..host.logging_setup import get_logger
from ..process import NO_WINDOW
from ..backend.cpp.engine import AUDIO_PROGRAM, DATA, LM_PROGRAM, program_directory
from ..host.encoding import child_environment

log = get_logger("profile")

def cpp_program(name):
    """The installed C++ program, or the place a package would put it when none is installed.

    The names already carry the platform's suffix. A missing program is reported with the
    other missing files of a route, so this returns a path instead of raising.
    """
    try:
        return program_directory(name) / name
    except FileNotFoundError:
        return DATA / "cpp" / name


def output(command, timeout=6, environment=None):
    try:
        return subprocess.check_output(
            command,
            timeout=timeout,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            creationflags=NO_WINDOW,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# System and worker Pythons can differ. Query packages and the actual torch device in
# the selected interpreter; exiting the probe releases any device context it acquired.
PROBE = """
import json, sys
from importlib.metadata import PackageNotFoundError, version
packages = {}
for name in ("mlx", "mlx-lm", "mlx-dspark", "torch", "numpy", "transformers"):
    try:
        packages[name] = version(name)
    except PackageNotFoundError:
        pass
gpu = {}
if "torch" in packages and sys.argv[1] == "gpu":
    try:
        import torch
        if torch.backends.mps.is_available():
            gpu = dict(runtime="metal")
    except Exception:
        pass
print(json.dumps(dict(python=sys.version.split()[0], packages=packages, gpu=gpu)))
"""


def environment(python, gpu):
    lines = output(
        [python, "-c", PROBE, "gpu" if gpu else "packages"], timeout=45, environment=child_environment()
    ).splitlines()
    try:
        return json.loads(lines[-1])
    except (IndexError, ValueError):
        return {"packages": {}, "gpu": {}, "probe_error": f"Could not inspect {python}"}


def detect(args):
    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    audio = environment(args.audio_python, apple)
    ar = audio if args.ar_python == args.audio_python else environment(args.ar_python, False)
    gpu = audio["gpu"].copy()
    if apple:
        displays = output(["system_profiler", "SPDisplaysDataType", "-json"])
        names = [d.get("sppci_model") for d in json.loads(displays or "{}").get("SPDisplaysDataType", [])]
        gpu.update(name=next(filter(None, names), "Apple Silicon"), runtime="metal")
    try:
        ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20
    except (AttributeError, OSError, ValueError):
        value = output(["/usr/sbin/sysctl", "-n", "hw.memsize"]) if apple else ""
        ram = int(value) // 2**20 if value.isdigit() else None
    if apple:
        gpu["total_mib"] = ram
    root = Path(__file__).resolve().parents[2]
    revision = output(["git", "-C", str(root), "rev-parse", "HEAD"]) if (root / ".git").exists() else ""
    modified = (
        bool(output(["git", "-C", str(root), "status", "--porcelain", "--", "acemusic", "src/cpp", "rust"]))
        if revision
        else None
    )
    # An installed wheel or two working trees at the same commit can contain different code.
    package = Path(__file__).resolve().parents[1]
    source = hashlib.sha256()
    for path in sorted(package.rglob("*.py")):
        source.update(path.relative_to(package).as_posix().encode() + b"\0" + path.read_bytes())
    return dict(
        system=platform.system(),
        os_version=platform.platform(),
        arch=platform.machine(),
        ram_mib=ram,
        gpu=gpu,
        unified_memory=apple,
        ar_environment=ar,
        audio_environment=audio,
        revision=revision or None,
        modified_source=modified,
        python_source_sha256=source.hexdigest(),
    )


def routes(args, device):
    """Prefer MLX on Apple Silicon; retain the native C++ and explicit PyTorch paths."""
    if args.commands:
        return ["configured"]
    if args.backend:
        return [args.backend]
    if not device["unified_memory"]:
        return ["cpp"]
    missing = None
    for bits in (4, 8, 16):
        try:
            configuration(args, device, "mlx", bits)
            return ["mlx"]
        except Unavailable as error:
            missing = missing or error
    log.warning("The mlx audio backend cannot start ({}); the benchmark falls back to the C++ programs, whose DiT and decoder are much slower", missing)
    return ["cpp"]


class Unavailable(Exception):
    """A required local weight, executable or worker environment is missing."""


def language_model_for(backend, device):
    """The native LM for each product backend."""
    return "transformers" if backend == "pytorch" else backend


def configuration(args, device, backend, bits):
    """Resolve real weights for this cell. Missing variants may never fall back to BF16."""
    config = copy(args)
    config.backend = backend
    config.staged = False
    config.bits = bits
    config.audio_device = args.audio_device if args.backend == backend else None
    # A cpp route pairs with acemusic-lm; the frameworks' routes keep their own runtime.
    config.lm_backend = None if backend == "cpp" else "mlx" if backend == "mlx" else "transformers"
    config.target = args.target or args.models / "lm"
    if backend == "mlx" and args.target is None and bits is not None:
        # The folder the executor loads at this width: quantized ahead of time when installed.
        config.target = mlx_language_model(args.models, bits)
    config.dit = args.dit or args.models / "dit"
    config.decoder = args.decoder or args.models / "decoder"
    env = {}
    label = {4: "INT4", 8: "INT8", 16: "BF16", None: "configured"}[bits]
    required = []
    metadata_extra = {}
    if backend == "configured":
        return config, env, {"format": label, "commands": str(args.commands)}
    if backend == "cpp":
        folder = args.models / "gguf"
        filename = {4: "lm-Q4_K_M.gguf", 8: "lm-Q8_0.gguf", 16: "lm.gguf"}[bits]
        label = {4: "Q4_K_M", 8: "Q8_0", 16: "F16"}[bits]
        config.lm_backend = "cpp"
        programs = [cpp_program(name) for name in (LM_PROGRAM, AUDIO_PROGRAM)]
        required = [
            *programs,
            folder / filename,
            folder / "lm.gguf",
            folder / "dit.gguf",
            folder / "decoder.gguf",
        ]
        weights = folder / filename
        # The same choice the executor makes: the quantized draft model unless 16 bits asked.
        drafter = converted_drafter(folder, bits)
    else:
        ar = device["ar_environment"]["packages"]
        audio = device["audio_environment"]["packages"]
        if backend == "mlx":
            if not ({"mlx", "mlx-dspark", "mlx-lm"} <= ar.keys() and "mlx" in audio):
                raise Unavailable("MLX worker environment is missing")
            config.drafter = args.drafter or args.models / "drafter"
            required.append(config.drafter / "model.safetensors")
            label = f"affine INT{bits}, group 64" if bits < 16 else "BF16"
        elif backend == "pytorch":
            if not {"torch", "transformers"} <= ar.keys() or "torch" not in audio:
                raise Unavailable("PyTorch and Transformers are required for MPS or CPU inference")
            if bits != 16:
                raise Unavailable("The Transformers baseline supports BF16 only; use MLX or C++ for 4/8-bit weights")
            config.lm_backend = "transformers"
            if config.target.joinpath("config.json").is_file() and checkpoint_scheme(config.target) != "bf16":
                raise Unavailable("The Transformers baseline needs the released BF16 checkpoint")
            label = "BF16"
        else:
            raise Unavailable("Unsupported M1-Music profile backend")
        if config.lm_backend != "cpp":
            weights = config.target / "model.safetensors"
            drafter = config.drafter
            required.extend(
                [
                    weights,
                    config.target / "loop/weights.safetensors",
                    config.dit / "weights.safetensors",
                    config.decoder,
                ]
            )
    for path in required:
        if not path.exists():
            raise Unavailable(f"Missing {path}")
    metadata = dict(
        format=label,
        weights=str(weights),
        weight_bytes=weights.stat().st_size,
        drafter=str(drafter) if drafter and drafter.exists() else None,
        dit=str(required[-2]) if backend == "cpp" else str(config.dit),
        decoder=str(required[-1]) if backend == "cpp" else str(config.decoder),
        **metadata_extra,
    )
    for name in ("target", "dit", "decoder"):
        path = getattr(config, name) / "config.json"
        if path.is_file():
            metadata[f"{name}_config_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    if backend == "cpp":
        metadata["executables"] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in programs}
    settings = {**os.environ, **env}
    names = ("ACEMUSIC_LOW_VRAM", "ACEMUSIC_PARK_ENCODERS", "ACEMUSIC_ENCODER_BITS")
    metadata["environment"] = {k: settings[k] for k in names if k in settings}
    return config, env, metadata
