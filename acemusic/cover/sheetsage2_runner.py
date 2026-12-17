"""Run optional local SheetSage2 models with the M1-Music Python 3.13 interpreter.
The model folder supplies weights and code, never a Python environment.
"""

import argparse
import hashlib
import json
from importlib.util import find_spec
from importlib.metadata import PackageNotFoundError, version
import sys
import time
from pathlib import Path


def device_name(torch):
    """Apple Metal when available, otherwise CPU."""
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def release_mps_cache(torch, event):
    """Release unused Metal buffers when SheetSage2 reports decoding progress."""
    if event.get("stage") == "decoding":
        # BART grows its key/value tensors on every step. On MPS the discarded
        # sizes accumulate in the allocator even though live tensors stay small.
        torch.mps.synchronize()
        torch.mps.empty_cache()


def missing_dependencies():
    """Verify the same native runtime and pinned extension versions, without loading weights."""
    if sys.version_info[:2] != (3, 13):
        return ["Python 3.13"]
    from packaging.specifiers import SpecifierSet

    required = {
        "torch": ("torch", ">=2.14"),
        "torchaudio": ("torchaudio", "==2.11.1"),
        "transformers": ("transformers", ">=5.20"),
        "mir_eval": ("mir-eval", "==0.8.2"),
        "pretty_midi": ("pretty-midi", "==0.2.11.post0"),
        "mido": ("mido", "==1.3.3"),
        "soundfile": ("soundfile", ">=0.13"),
    }
    missing = []
    for module, (distribution, spec) in required.items():
        try:
            if find_spec(module) is None or version(distribution) not in SpecifierSet(spec):
                missing.append(f"{distribution}{spec}")
        except (ImportError, ValueError, PackageNotFoundError):
            missing.append(f"{distribution}{spec}")
    return missing


def missing_models(model_dir, encoder_dir, inventory=None):
    """Check inventory sizes and pinned source/config hashes before trusting local code.

    Weight files are checked for size here, not fully rehashed on every status call.
    The downloader verifies all file hashes; the model also verifies its parent weights.
    """
    if inventory is None:
        inventory = json.loads((Path(__file__).parents[1] / "data/addons.json").read_text(encoding="utf-8"))
    folders = {"m-a-p/SheetSage2": model_dir, "m-a-p/MERT-v2-FullSong": encoder_dir}
    missing = []
    for component in inventory:
        folder = folders.get(component["repository"])
        if folder is None:
            continue
        for item in component["files"]:
            path = folder / item["path"]
            try:
                valid = path.is_file() and path.stat().st_size == item["size"]
                # Git blob hashes are recorded for all small source, configuration and metadata.
                if valid and item.get("git_oid"):
                    source = path.read_bytes()
                    valid = hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest() == item["git_oid"]
            except OSError:
                valid = False
            if not valid:
                missing.append(f"{folder.name}/{item['path']} (missing or unverified)")
    return missing


def write_result(args, result):
    text = json.dumps(result, ensure_ascii=False)
    if args.result:
        args.result.write_text(text, encoding="utf-8")
    else:
        print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--runtime-check", action="store_true", help="verify shared runtime package versions only")
    parser.add_argument("--check", action="store_true", help="check the installation without transcribing")
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--melody-only", action="store_true")
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    if args.runtime_check:
        missing = missing_dependencies()
        write_result(args, {"ok": not missing, "missing": missing, "python_version": sys.version.split()[0]})
        return
    if args.root is None:
        parser.error("--root is required unless --runtime-check is used")
    model_dir = args.root / "SheetSage2"
    encoder_dir = args.root / "MERT-v2-FullSong"

    missing = missing_dependencies()
    models = missing_models(model_dir, encoder_dir)
    if missing or models:
        if args.check:
            write_result(args, {"ok": False, "missing": missing + models,
                                "python_version": sys.version.split()[0]})
            return
        raise RuntimeError("M1-Music shared runtime or local SheetSage2 model incomplete: " + ", ".join(missing + models))
    import torch
    import transformers
    from transformers import AutoModel

    if args.check:
        # Import the actual extension packages and native ABI, without opening model weights.
        import torchaudio, mir_eval, pretty_midi, mido, soundfile
        result = {
            "ok": True,
            "missing": [],
            "encoder": "MERT-v2-FullSong",
            "device": device_name(torch),
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "torchaudio": torchaudio.__version__,
            "python_version": sys.version.split()[0],
        }
    else:
        device = device_name(torch)
        started = time.perf_counter()
        extra = {"base_model_path": str(encoder_dir), "local_files_only": True}
        model = AutoModel.from_pretrained(str(model_dir), trust_remote_code=True, **extra).eval().to(device)
        loaded = time.perf_counter()
        # The library passes FLAC. Use the model's waveform API, not FFmpeg.
        import soundfile as sf
        samples, rate = sf.read(str(args.audio), dtype="float32", always_2d=True)
        import numpy as np
        if rate <= 0 or len(samples) == 0 or not np.isfinite(samples).all():
            raise ValueError("SheetSage2 requires finite nonempty audio")
        source = np.ascontiguousarray(samples.T)
        duration = len(samples) / rate
        kwargs = {"sampling_rate": rate}
        if device == "mps":
            kwargs["progress"] = lambda event: release_mps_cache(torch, event)
        output = model.transcribe(source, output_dir=str(args.out), melody_only=args.melody_only, **kwargs)
        result = {
            "abc": output.get("abc") or "",
            "abc_error": output.get("abc_error"),
            "warnings": output.get("warnings") or [],
            "device": device,
            "seconds": duration,
            "load_seconds": round(loaded - started, 1),
            "transcribe_seconds": round(time.perf_counter() - loaded, 1),
        }
    write_result(args, result)


if __name__ == "__main__":
    main()
