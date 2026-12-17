"""Regressions that can otherwise make a faster-looking report measure the wrong work."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from acemusic.backend.cpp.lm import AceMusicFlashLoopLM as CppLM
from acemusic.lm.stages import Cancel
from acemusic.options import SAMPLING_DEFAULTS
from acemusic.profile import device as device_module
from acemusic.profile.device import Unavailable, configuration, language_model_for, routes
from acemusic.profile.memory import MemoryProbe, Sampler
from acemusic.profile.metrics import Sample, failure, occupied
from acemusic.profile.runner import Benchmark, Cancellation, RECIPE, load_suite, matrix, skip_reason
from acemusic.profile.selection import catalog


class ProfileTest(unittest.TestCase):
    def test_metal_memory_probe_only_uses_ioreg(self):
        with patch("acemusic.profile.memory.output", return_value='"In use system memory" = 104857600') as query:
            self.assertEqual(MemoryProbe({"gpu": {"runtime": "metal"}}).gpu_mib(), 100)
            query.assert_called_once_with(["ioreg", "-r", "-d", "1", "-c", "AGXAccelerator", "-l"])
        with patch("acemusic.profile.memory.output") as query:
            self.assertIsNone(MemoryProbe({"gpu": {"runtime": "cuda"}}).gpu_mib())
            query.assert_not_called()

    def test_live_rate_tracks_token_deltas_and_finalizes_each_stage(self):
        with TemporaryDirectory() as temp:
            sample = Sample(Path(temp), {"seed": 1, "redo": 16, "duration": None}, "01")
            for tokens, seconds in [(0, 0.0), (60, 0.5), (100, 1.0)]:
                sample.emit("lm_progress", stage="abc", tokens=tokens, seconds=seconds)
            reading = sample.live_sample(sample.started)
            self.assertEqual(reading["live_stage"]["tok_s"], 80)
            self.assertNotIn("generation_seconds", reading)
            sample.emit("stage_end", stage="abc", tokens=100, seconds=1.0)
            sample.emit("lm_progress", stage="music", tokens=0, seconds=0.0)
            reading = sample.live_sample(sample.started)
            self.assertEqual(reading["stages"]["abc"]["tok_s"], 100)
            self.assertIsNone(reading["live_stage"]["tok_s"])

    def test_full_song_suite_preserves_original_inputs_and_model_selected_duration(self):
        cases = load_suite()["samples"]
        self.assertEqual([c["index"] for c in cases], [0, 50, 101, 161])
        self.assertEqual([c["seed"] for c in cases], [20261128 + c["index"] for c in cases])
        self.assertEqual(sum(c["kind"] == "instrumental" for c in cases), 1)
        for case in cases:
            self.assertTrue(case["caption"])
            options = dict(RECIPE, **case)
            self.assertTrue(options["abc"] and options["music"])
            self.assertNotIn("duration", options)
            self.assertNotIn("max_duration", options)

    def test_auto_routes_select_only_one_backend(self):
        args = SimpleNamespace(commands=None, backend=None)
        mac = {"unified_memory": True, "gpu": {"runtime": "metal"}}
        with patch("acemusic.profile.device.configuration") as probe:
            self.assertEqual(routes(args, mac), ["mlx"])
            probe.assert_called_once_with(args, mac, "mlx", 4)
            for runtime in ("cuda", "rocm"):
                self.assertEqual(routes(args, {"unified_memory": False, "gpu": {"runtime": runtime}}), ["cpp"])
            probe.side_effect = Unavailable("missing weights")
            self.assertEqual(routes(args, mac), ["cpp"])
        args.backend = "cpp"
        self.assertEqual(routes(args, mac), ["cpp"])

    def test_a_fallback_to_the_cpp_audio_programs_says_why(self):
        """The C++ decoder is much slower; a run only measures it after naming what was missing."""
        args = SimpleNamespace(commands=None, backend=None)
        device = {"unified_memory": True, "gpu": {"runtime": "metal"}}
        with patch(
            "acemusic.profile.device.configuration",
            side_effect=Unavailable("Missing models/decoder/config.json"),
        ):
            with patch.object(device_module.log, "warning") as warned:
                self.assertEqual(routes(args, device), ["cpp"])
        message = str(warned.call_args)
        self.assertIn("mlx", message)
        self.assertIn("models/decoder/config.json", message)
        self.assertIn("slower", message)

    def test_a_catalog_with_no_route_carries_the_reason_each_backend_gave(self):
        """Without a device to select, the CLI has to say which file or package is missing."""
        args = SimpleNamespace(commands=None, backend=None, models=Path("models"), audio_python="/opt/venv/bin/python")
        device = {
            "unified_memory": True,
            "gpu": {"runtime": "metal"},
            "arch": "arm64",
            "audio_environment": {"packages": {"torch": "2.14.0"}, "gpu": {"runtime": "metal"}},
            "revision": "abc123",
        }
        with (
            patch("acemusic.profile.selection.detect", return_value=device),
            patch("acemusic.profile.selection.routes", return_value=["pytorch"]),
            patch(
                "acemusic.profile.selection.configuration",
                side_effect=Unavailable("PyTorch and Transformers are required for MPS or CPU inference"),
            ),
        ):
            options = catalog(args)
        self.assertEqual(options["devices"], [])
        self.assertEqual(set(options["unavailable"]), {"mlx", "pytorch", "cpp"})
        self.assertIn("MPS or CPU", options["unavailable"]["pytorch"])
        # The interpreter and the packages it has are reported with the failure, so a
        # service that kept an older environment is visible.
        self.assertEqual(options["python"], "/opt/venv/bin/python")
        self.assertEqual(options["packages"], {"torch": "2.14.0"})
        self.assertEqual(options["revision"], "abc123")
        self.assertNotIn("probe_error", options)

    def test_a_native_route_does_not_warn_about_the_cpp_programs(self):
        args = SimpleNamespace(commands=None, backend=None)
        device = {"unified_memory": True, "gpu": {"runtime": "metal"}}
        with patch("acemusic.profile.device.configuration"):
            with patch.object(device_module.log, "warning") as warned:
                self.assertEqual(routes(args, device), ["mlx"])
        warned.assert_not_called()

    def test_cpp_finishes_decoding_a_forced_plan_prefix_before_sampling(self):
        # Fixed-duration songs continue from a partially written plan. The
        # real tokenizer and sampler both read replies from the same C++ process.
        class Program:
            streaming = False
            replies = iter(("token 31 41", "end stop 99"))

            def send(self, command):
                self.streaming = command.startswith("sample ")

            def line(self):
                return next(self.replies)

        program = Program()
        model = object.__new__(CppLM)
        model.program = program
        model.first, model.last = 100, 110
        model.text_limit, model.think_id = 50, 99
        model.stops = [98]
        model.sampling = SAMPLING_DEFAULTS
        state = {"stage": "plan", "prefix": [7], "ids": [23]}
        events = []

        def decode(ids):
            self.assertFalse(program.streaming, "Detokenize would consume a reply for sample")
            self.assertEqual(ids, [23])
            return "duration: 16\n"

        def emit(event, **values):
            events.append(values)

        with TemporaryDirectory() as folder, patch.object(model, "decode", side_effect=decode):
            stop = model.sample(state, seed=1, limit=8, cancel=Cancel(Path(folder) / "stop"), emit=emit)
        self.assertEqual(stop, ("stop", 99))
        self.assertEqual(state["ids"], [23, 31])
        self.assertEqual(events[0]["text"], "duration: 16\nA")

    def test_concurrent_tokens_use_the_union_of_stage_times(self):
        # The two requests overlap by 3 seconds. A resumed plan pass adds one more second.
        self.assertEqual(occupied([(6, 7), (0, 4), (1, 5)]), 6)

    def test_concurrency_and_audio_oom_have_different_scope(self):
        rows = matrix(["mlx", "cpp"])
        self.assertEqual(len(rows), 36)
        self.assertEqual([r["concurrency"] for r in rows[:6]], [1, 2, 4] * 2)
        self.assertTrue(skip_reason(rows[2], [(rows[1], "ar")]))
        self.assertFalse(skip_reason(rows[6], [(rows[1], "ar")]))  # INT8 ×1 is still viable.
        self.assertFalse(skip_reason(rows[5], [(rows[1], "ar")]))  # Whole-song uses a different schedule.
        self.assertFalse(skip_reason(rows[2], [(rows[1], "decoder")]))
        self.assertFalse(skip_reason(rows[18], [(rows[0], "lm_load")]))
        self.assertTrue(all(skip_reason(row, [(rows[6], "ar")]) for row in rows[12:18]))

    def test_only_first_int8_load_is_observed_oom(self):
        launches = []

        class Worker:
            ready = {"backend": "fixture"}

            def wait_ready(self):
                if launches[-1] == 8:
                    raise RuntimeError("CUDA out of memory")

        class Fixture:
            max_batch = 4

            def __init__(self, bits, logs, on_load=None, quiet=False):
                launches.append(bits)
                self.workers = dict.fromkeys(("lm", "dit", "decoder"), Worker())

            def run(self, warm):
                warm.status = "complete"
                warm.timeline.committed = 1

            def close(self):
                pass

        with TemporaryDirectory() as folder, Cancellation(Path(folder) / "cancel") as stop:
            bench = Benchmark(SimpleNamespace(full=True, models=Path(folder)), stop, lambda *unused: None)

            def loaded(args, device, backend, bits):
                return SimpleNamespace(bits=bits, commands=None), {}, {"format": str(bits)}

            module = "acemusic.profile.runner."
            with (
                patch(module + "detect", return_value={"gpu": {}}),
                patch(module + "routes", return_value=["mlx"]),
                patch(module + "configuration", side_effect=loaded),
                patch(module + "worker_commands", side_effect=lambda config: config.bits),
                patch(module + "MeasuredPipeline", Fixture),
                patch.object(bench, "measure_row", side_effect=lambda row, *_: row.update(status="unsupported")),
            ):
                bench.run(Path(folder))
        self.assertEqual(launches, [4, 8])
        self.assertEqual(bench.rows[6]["status"], "oom")
        self.assertEqual(bench.rows[6]["stage"], "lm_load")
        self.assertTrue(all(row["status"] == "skipped" for row in bench.rows[7:]))

    def test_peak_increase_includes_shared_startup_and_requires_two_readings(self):
        sampler = Sampler(None, None, baseline=2048, startup_peak=5120)
        sampler.peaks["device_used_mib"] = 4096
        self.assertEqual(sampler.readings()["device_peak_increase_mib"], 3072)
        sampler.peaks["device_used_mib"] = 6144
        self.assertEqual(sampler.readings()["device_peak_increase_mib"], 4096)
        sampler.baseline = None
        self.assertIsNone(sampler.readings()["device_peak_increase_mib"])
        self.assertIsNone(Sampler(None, None, baseline=2048).readings()["device_peak_increase_mib"])

    def test_device_capacity_never_invents_an_oom(self):
        self.assertEqual(failure("ar", "model worker exited: -9")["status"], "error")
        self.assertEqual(failure("ar", "model worker exited: -9", diagnostics="HIP out of memory")["status"], "oom")
        self.assertEqual(failure("dit", "", "MemoryError")["status"], "oom")

    def test_pytorch_profiles_only_the_bf16_transformers_route(self):
        device = dict(
            ar_environment={"packages": {"torch": "t", "transformers": "t"}},
            audio_environment={"packages": {"torch": "t"}, "gpu": {"runtime": "metal"}},
            gpu={"runtime": "metal", "total_mib": 16384},
            unified_memory=True,
        )
        with TemporaryDirectory() as folder:
            root = Path(folder)
            args = SimpleNamespace(models=root, target=None, dit=None, decoder=None,
                                   drafter=None, backend="pytorch", audio_device=None)
            for name in ("lm/loop", "dit", "decoder"):
                (root / name).mkdir(parents=True)
            (root / "lm/config.json").write_text("{}")
            for name in ("lm/model.safetensors", "lm/loop/weights.safetensors", "dit/weights.safetensors"):
                (root / name).touch()
            config, env, metadata = configuration(args, device, "pytorch", 16)
            self.assertEqual(config.lm_backend, "transformers")
            self.assertEqual(config.bits, 16)
            self.assertEqual(metadata["format"], "BF16")
            self.assertEqual(env, {})
            for bits in (4, 8):
                with self.assertRaisesRegex(Unavailable, "BF16 only"):
                    configuration(args, device, "pytorch", bits)
        self.assertEqual(language_model_for("pytorch", device), "transformers")
        self.assertEqual({r["bits"] for r in matrix(["pytorch"], device)}, {16})
