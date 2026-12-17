"""Test the standalone SheetSage2 runner without installing model packages."""

import sys
import numpy as np
import soundfile
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

from acemusic.cover import sheetsage2_runner as runner


class CoverMemoryTests(unittest.TestCase):
    def run_transcription(self, device):
        torch = Mock()
        torch.backends.mps.is_available.return_value = device == "mps"
        transformers = Mock()
        model = transformers.AutoModel.from_pretrained.return_value.eval.return_value.to.return_value

        def transcribe(audio, **options):
            if device == "mps":
                progress = options["progress"]
                progress({"stage": "encoding"})
                torch.mps.empty_cache.assert_not_called()
                for count in (64, 128):
                    progress({"stage": "decoding", "tokens": count})
                progress({"stage": "complete"})
            else:
                self.assertNotIn("progress", options)
            return {"abc": "X:1"}

        model.transcribe.side_effect = transcribe
        with TemporaryDirectory() as folder:
            args = [
                "runner",
                "--root",
                folder,
                "--audio",
                str(Path(folder) / "song.flac"),
                "--out",
                folder,
                "--result",
                str(Path(folder) / "result.json"),
            ]
            soundfile.write(Path(folder) / "song.flac", np.zeros(480, dtype=np.float32), 48000)
            modules = {"torch": torch, "transformers": transformers}
            with (
                patch.dict(sys.modules, modules),
                patch.object(sys, "argv", args),
                patch.object(runner, "missing_dependencies", return_value=[]),
                patch.object(runner, "missing_models", return_value=[]),
            ):
                runner.main()
        model.transcribe.assert_called_once()
        return torch.mps.method_calls

    def test_metal_releases_buffers_at_each_decoding_report(self):
        self.assertEqual(self.run_transcription("mps"), [call.synchronize(), call.empty_cache()] * 2)

    def test_other_devices_keep_existing_arguments(self):
        for device in ("cpu",):
            with self.subTest(device=device):
                self.assertEqual(self.run_transcription(device), [])

    def test_existing_external_environment_is_ignored(self):
        from acemusic.cover.library import environment_python
        with TemporaryDirectory() as folder:
            external = Path(folder) / ".venv/bin/python"
            external.parent.mkdir(parents=True)
            external.touch()
            self.assertEqual(environment_python(Path(folder)), Path(sys.executable))
            self.assertNotEqual(environment_python(Path(folder)), external)

    def test_incomplete_runtime_reports_missing_without_loading_models(self):
        import json
        with TemporaryDirectory() as folder:
            result = Path(folder) / "result.json"
            with (patch.object(sys, "argv", ["runner", "--root", folder, "--check", "--result", str(result)]),
                  patch.object(runner, "missing_dependencies", return_value=["torchaudio"]),
                  patch.object(runner, "missing_models", return_value=[])):
                runner.main()
            self.assertEqual(json.loads(result.read_text())["missing"], ["torchaudio"])
            self.assertFalse(json.loads(result.read_text())["ok"])


    def test_rejects_incompatible_audio_extension(self):
        versions = {"torch": "2.14.0", "torchaudio": "2.11.1",
                    "transformers": "5.20.2", "mir-eval": "0.8.2",
                    "pretty-midi": "0.2.11.post0", "mido": "1.3.3",
                    "soundfile": "0.13.1"}
        with (patch.object(runner, "find_spec", return_value=True),
              patch.object(runner, "version", side_effect=versions.__getitem__)):
            self.assertEqual(runner.missing_dependencies(), [])
            versions["torchaudio"] = "2.8.0"
            self.assertEqual(runner.missing_dependencies(), ["torchaudio==2.11.1"])

    def test_same_size_remote_code_modification_is_rejected(self):
        import hashlib
        with TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "SheetSage2"
            model.mkdir()
            code = model / "trusted.py"
            data = b"pass"
            code.write_bytes(data)
            inventory = [{"repository": "m-a-p/SheetSage2", "files": [
                {"path": "trusted.py", "size": len(data),
                 "git_oid": hashlib.sha1(b"blob 4\0" + data).hexdigest()}]}]
            self.assertEqual(runner.missing_models(model, root / "encoder", inventory), [])
            code.write_bytes(b"exec")
            self.assertEqual(len(runner.missing_models(model, root / "encoder", inventory)), 1)
