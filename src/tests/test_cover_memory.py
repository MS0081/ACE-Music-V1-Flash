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
            report = json.loads(result.read_text())
            self.assertFalse(report["ok"])
            self.assertEqual(report["python_version"], sys.version.split()[0])
            self.assertNotIn("python", report)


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


class TranscriptionLifecycleTests(unittest.TestCase):
    def executor(self, folder):
        from types import SimpleNamespace
        from acemusic.engine import Executor
        executor = Executor(SimpleNamespace(out=Path(folder), fixed_window=False, bits=8), Mock())
        executor.info["readiness"] = "ready"
        executor.pipeline = Mock()
        # No model loading in this unit regression. The actual locked models are
        # separately exercised by the native Mac acceptance probe.
        executor.bootstrap = Mock(side_effect=lambda: executor.info.update(readiness="ready"))
        return executor

    def test_cover_preflight_preserves_interpreter_path_and_version(self):
        from acemusic.cover.library import SheetSage2
        with TemporaryDirectory() as folder:
            executor = self.executor(folder)
            with patch.object(SheetSage2, "run", return_value={"ok": True, "python_version": "3.13.18", "device": "mps"}):
                report = executor.handle("cover_check", {"folder": folder})
            self.assertEqual(report["python"], sys.executable)
            self.assertEqual(report["python_version"], "3.13.18")
            self.assertTrue(report["ready"])

    def test_transcription_parks_models_and_restores_after_success(self):
        from acemusic.cover.library import SheetSage2
        with TemporaryDirectory() as folder:
            executor = self.executor(folder)
            resident = executor.pipeline
            audio = np.zeros((480, 2), dtype=np.float32)
            def transcribe(model, *args, cancel):
                resident.close.assert_called_once()
                self.assertIsNone(executor.pipeline)
                self.assertEqual(executor.info["readiness"], "cold")
                path = Path(args[1])
                self.assertEqual(soundfile.info(path).frames, 480)
                self.assertFalse(cancel.is_set())
                return {"abc": "X:1\nK:C\nCDEF|", "transcribe_seconds": 1.0}
            with patch.object(SheetSage2, "run", side_effect=transcribe):
                response = executor.transcribe_score(audio, folder)
            executor.thread.join(timeout=3)
            executor.bootstrap.assert_called_once()
            self.assertEqual(executor.args.bits, 8)
            self.assertEqual(response["source"], "sheetsage2")
            self.assertFalse(list(Path(folder).glob("m1-score-*")))

    def test_transcription_failure_restores_and_cleans(self):
        from acemusic.cover.library import SheetSage2
        with TemporaryDirectory() as folder:
            executor = self.executor(folder)
            resident = executor.pipeline
            def fail(*args, **kwargs):
                resident.close.assert_called_once()
                raise RuntimeError("synthetic transcription failure")
            with patch.object(SheetSage2, "run", side_effect=fail):
                with self.assertRaisesRegex(RuntimeError, "synthetic transcription failure"):
                    executor.transcribe_score(np.zeros((480, 2), dtype=np.float32), folder)
            executor.thread.join(timeout=3)
            executor.bootstrap.assert_called_once()
            self.assertFalse(list(Path(folder).glob("m1-score-*")))

    def test_transcription_shutdown_never_restarts_models(self):
        from acemusic.cover.library import SheetSage2
        with TemporaryDirectory() as folder:
            executor = self.executor(folder)
            resident = executor.pipeline
            def cancel(*args, **kwargs):
                executor.shutting_down.set()
                raise RuntimeError("cancelled")
            with patch.object(SheetSage2, "run", side_effect=cancel):
                with self.assertRaisesRegex(RuntimeError, "cancelled"):
                    executor.transcribe_score(np.zeros((480, 2), dtype=np.float32), folder)
            resident.close.assert_called_once()
            executor.bootstrap.assert_not_called()
            self.assertEqual(executor.info["readiness"], "cold")
            self.assertFalse(list(Path(folder).glob("m1-score-*")))

    def test_cold_service_remains_cold_after_transcription(self):
        from acemusic.cover.library import SheetSage2
        with TemporaryDirectory() as folder:
            executor = self.executor(folder)
            executor.info["readiness"] = "cold"
            executor.pipeline = None
            with patch.object(SheetSage2, "run", return_value={"abc":"X:1", "transcribe_seconds":0.1}):
                executor.transcribe_score(np.zeros((480, 2), dtype=np.float32), folder)
            executor.bootstrap.assert_not_called()
            self.assertEqual(executor.info["readiness"], "cold")

    def test_real_runner_process_is_reaped_on_shutdown(self):
        import os
        import threading
        import time
        from acemusic.cover.library import _run_cancellable
        with TemporaryDirectory() as folder:
            marker = Path(folder) / "child.pid"
            cancel = threading.Event()
            def stop():
                deadline = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                cancel.set()
            thread = threading.Thread(target=stop)
            thread.start()
            try:
                with self.assertRaisesRegex(RuntimeError, "shutting down"):
                    _run_cancellable(
                        [sys.executable, "-B", "-c",
                         "import os,sys,time;open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(60)",
                         str(marker)], {"text":True}, 10, cancel)
            finally:
                thread.join(timeout=6)
            self.assertTrue(marker.exists())
            with self.assertRaises(ProcessLookupError):
                os.kill(int(marker.read_text()), 0)

    def test_runner_timeout_reaps_child(self):
        import os
        import subprocess
        from threading import Event
        from acemusic.cover.library import _run_cancellable
        with TemporaryDirectory() as folder:
            marker = Path(folder) / "child.pid"
            with self.assertRaises(subprocess.TimeoutExpired):
                _run_cancellable(
                    [sys.executable, "-B", "-c",
                     "import os,sys,time;open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(60)",
                     str(marker)], {"text":True}, 0.8, Event())
            self.assertTrue(marker.exists())
            with self.assertRaises(ProcessLookupError):
                os.kill(int(marker.read_text()), 0)


    def test_staged_model_metadata_survives_unloading_without_retaining_weights(self):
        from acemusic.pipeline import Pipeline
        with TemporaryDirectory() as path:
            executor = self.executor(path)
            executor.whole_song = False
            executor.args.commands = "fixture"
            pipeline = Pipeline.__new__(Pipeline)
            lm = Mock(ready={"backend":"mlx", "weight_precision":"4-bit", "loop_depth":2})
            audio = Mock(ready={"backend":"mlx","device":"gpu"})
            pipeline.workers = {"lm":lm, "dit":audio, "decoder":audio}
            pipeline.staged = True
            pipeline.can_initialize = True
            pipeline.last_ready = {}
            executor.pipeline = pipeline
            pipeline.stop("lm")
            lm.close.assert_called_once()
            self.assertNotIn("lm", pipeline.workers)
            executor.refresh_info()
            self.assertEqual(executor.info["lm_backend"], "mlx")
            self.assertEqual(executor.info["flash_precision"], "4-bit")
            self.assertEqual(executor.info["loop_depth"], 2)
            self.assertFalse(executor.info["lm_resident"])
            self.assertTrue(executor.info["audio_resident"])
            pipeline.stop("dit","decoder")
            audio.close.assert_called_once()
            executor.refresh_info()
            self.assertEqual(executor.info["audio_backend"], "mlx")
            self.assertFalse(executor.info["audio_resident"])
