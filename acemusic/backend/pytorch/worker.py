"""Run the PyTorch DiT and spectral decoder for the music session coordinator."""

import argparse
from pathlib import Path
import sys

from ...host.accelerator import select_device
from ...host.loading import model_load, report_model_loads
from ...host.encoding import utf8_streams
from ...host.logging_setup import configure, get_logger
from ..audio import audio_handler, serve_requests

log = get_logger("audio/pytorch")


def serve(args):
    """Load both models once. Keep model diagnostics off the JSON reply stream."""
    output = sys.stdout
    sys.stdout = sys.stderr
    # Loader events and replies are read as UTF-8 whatever the machine's code page is.
    utf8_streams(output, sys.stderr)
    configure("audio/pytorch")
    import torch

    from .audio_decoder import AceMusicFlashAudioDecoder
    from .dit import AceMusicFlashDiT

    device = select_device(args.device)
    log.info("PyTorch audio worker on {}", device)

    def synchronize():
        if device.type == "mps":
            torch.mps.synchronize()

    with report_model_loads(output, "pytorch"):
        with model_load("DiT", args.dit):
            dit = AceMusicFlashDiT(args.dit, device=device)
            synchronize()
        with model_load("Audio decoder", args.decoder):
            decoder = AceMusicFlashAudioDecoder(args.decoder, device=device)
            synchronize()
    handle = torch.inference_mode()(
        audio_handler(
            dit,
            decoder,
            backend="pytorch",
            to_array=lambda values: torch.from_numpy(values).to(device),
            to_numpy=lambda values: torch.as_tensor(values).float().cpu().numpy(),
        )
    )
    ready = {"ready": "audio", "backend": "pytorch", "device": str(device)}
    serve_requests(output, ready, handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dit", type=Path, required=True)
    parser.add_argument("--decoder", type=Path, required=True)
    parser.add_argument("--device", choices=("mps", "cpu", "auto"), help="PyTorch audio device (default: Metal when available)")
    serve(parser.parse_args())


if __name__ == "__main__":
    main()
