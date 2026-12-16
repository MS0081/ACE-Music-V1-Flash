"""Run optional local SheetSage2 models with the M1-Music Python 3.13 interpreter.
The model folder supplies weights and code, never a Python environment.
"""

import argparse
import json
from importlib.util import find_spec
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
    """Provisional dependency check; this does not certify a model version."""
    if sys.version_info[:2] != (3, 13):
        return ["Python 3.13"]
    return [name for name in ("torch", "torchaudio", "transformers", "mir_eval", "pretty_midi", "mido", "soundfile")
            if find_spec(name) is None]


def missing_models(model_dir, encoder_dir):
    return [str(folder.name + "/" + name)
            for folder, names in ((model_dir, ("config.json", "model.safetensors", "infer.py")),
                                  (encoder_dir, ("config.json", "model.safetensors")))
            for name in names if not (folder / name).is_file()]


def write_result(args, result):
    text = json.dumps(result, ensure_ascii=False)
    if args.result:
        args.result.write_text(text, encoding="utf-8")
    else:
        print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--check", action="store_true", help="check the installation without transcribing")
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--melody-only", action="store_true")
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    model_dir = args.root / "SheetSage2"
    encoder_dir = args.root / "MERT-v2-FullSong"

    missing = missing_dependencies()
    models = missing_models(model_dir, encoder_dir)
    if missing or models:
        if args.check:
            write_result(args, {"ok": False, "missing": missing + models,
                                "python": sys.version.split()[0]})
            return
        raise RuntimeError("M1-Music shared runtime or local SheetSage2 model incomplete: " + ", ".join(missing + models))
    import torch
    import transformers
    from transformers import AutoModel

    if args.check:
        result = {
            "ok": True,
            "missing": [],
            "encoder": "MERT-v2-FullSong",
            "device": device_name(torch),
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "python": sys.version.split()[0],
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
        source = samples.T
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
