"""Opt-in real Mac score acceptance using already downloaded, pinned noncommercial weights.

No downloads, package installation or user library writes. Pass the existing
binary, interpreter and model root explicitly. With --flash-models, also verify
actual resident MLX workers park for transcription, restore, and generate audio.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def fixture_audio():
    import numpy as np
    import soundfile as sf

    rate = 48000
    samples = np.zeros(rate * 8, dtype=np.float32)
    for i, frequency in enumerate([261.6256, 329.6276, 391.9954, 523.2511, 440., 329.6276, 293.6648, 261.6256] * 2):
        x = np.arange(rate // 2, dtype=np.float32) / rate
        envelope = np.minimum(1, x * 100) * np.minimum(1, (0.5 - x) * 20)
        samples[i * rate // 2:(i + 1) * rate // 2] = 0.2 * envelope * (
            np.sin(2 * np.pi * frequency * x) + 0.24 * np.sin(4 * np.pi * frequency * x))
    buf = io.BytesIO()
    sf.write(buf, np.column_stack([samples, samples]), rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def descendants(parent):
    """Inspect only descendants of the service owned by this test."""
    children = {}
    todo = [parent]
    while todo:
        pid = todo.pop()
        query = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, text=True)
        for word in query.stdout.split():
            if not word.isdigit() or int(word) in children:
                continue
            child = int(word)
            out = subprocess.run(["/bin/ps", "-p", word, "-o", "command="],
                                 capture_output=True, text=True)
            if out.returncode == 0 and out.stdout.strip():
                children[child] = out.stdout.strip()
                todo.append(child)
    return children


def mlx_workers(children):
    return {pid for pid, command in children.items() if "acemusic.backend.mlx." in command}


def wait_ready(call, service, label, timeout=900):
    start = time.monotonic()
    last = None
    while time.monotonic() - start < timeout:
        if service.poll() is not None:
            raise RuntimeError(f"{label}: service exited {service.returncode}")
        try:
            info = call("/api/info", timeout=4)
        except OSError:
            time.sleep(1)
            continue
        state = info.get("readiness")
        if state != last:
            print(label, state, round(time.monotonic() - start, 1), flush=True)
            last = state
        if state == "failed":
            raise RuntimeError(f"{label}: {info}")
        if state == "ready":
            workers = mlx_workers(descendants(service.pid))
            assert workers and (info.get("lm_resident") or info.get("audio_resident")), info
            assert info.get("flash_precision") == "4-bit", info
            assert info.get("lm_backend") == "mlx" and info.get("audio_backend") == "mlx", info
            print(label + "_READY", {"workers": sorted(workers), "seconds": round(time.monotonic()-start, 2),
                  "lm_resident": info.get("lm_resident"), "audio_resident": info.get("audio_resident")}, flush=True)
            return workers
        time.sleep(2)
    raise TimeoutError(label)


def verify_generation(call, service, binary, env, work):
    import numpy as np
    import soundfile as sf

    start = time.monotonic()
    job = call("/api/sessions", {"caption": "A gentle acoustic instrumental piano melody, soft guitar, warm calm atmosphere",
                                 "lyrics": "", "duration": 10, "seed": 1129, "abc": False, "music": True})
    key = job["id"]
    print("REAL_FLASH_GENERATION_STARTED", key, flush=True)
    last = None
    while time.monotonic() - start < 1800:
        if service.poll() is not None:
            raise RuntimeError("Service exited during generation")
        current = call("/api/sessions/" + key, timeout=10)
        state = current["status"]
        if state != last:
            print("REAL_FLASH_GENERATION", state, round(time.monotonic()-start, 2), flush=True)
            last = state
        if state == "complete":
            break
        if state in ("failed", "stopped", "paused", "cancelled", "error"):
            raise RuntimeError(f"Unexpected generation status: {current}")
        time.sleep(3)
    else:
        raise TimeoutError("Actual Flash generation exceeded 1800 s")
    out = work / "generated.flac"
    export = subprocess.run([str(binary), "export", key, "-o", str(out), "--json"],
                            env=env, capture_output=True, text=True, timeout=120)
    assert export.returncode == 0, export.stderr
    audio, rate = sf.read(out, always_2d=True)
    assert rate == 48000 and audio.shape == (480000, 2), (rate, audio.shape)
    assert np.isfinite(audio).all() and np.sqrt(np.mean(audio**2)) > 1e-5
    print("REAL_FLASH_AUDIO_VERIFIED", {"frames": len(audio), "rate": rate, "channels": audio.shape[1],
          "rms": float(np.sqrt(np.mean(audio**2))), "bytes": out.stat().st_size,
          "seconds": round(time.monotonic()-start, 2)}, flush=True)
    assert call("/api/info")["readiness"] == "ready"


def accept(binary, python, models, work, flash_models=None):
    if not all((models / "sheetsage2" / folder / "model.safetensors").is_file()
               for folder in ("SheetSage2", "MERT-v2-FullSong")):
        raise ValueError("Both pinned, licensed model weights must already be present")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = f"http://127.0.0.1:{port}"
    (work / "tmp").mkdir()
    env = dict(os.environ, ACEMUSIC_PYTHON=str(python), ACEMUSIC_HOST=host,
               TMPDIR=str(work / "tmp"), ACEMUSIC_DEFER_MODELS="1", XDG_CONFIG_HOME=str(work / "config"),
               XDG_DATA_HOME=str(work / "data"), XDG_CACHE_HOME=str(work / "cache"),
               HF_HOME=str(work / "hf"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               PYTHONDONTWRITEBYTECODE="1", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    for key in ("HF_TOKEN", "HF_TOKEN_PATH", "ACEMUSIC_MODEL_REPOSITORY", "M1_MUSIC_DATA_DIR"):
        env.pop(key, None)

    def call(path, data=None, headers=None, timeout=20):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
            headers = {"Content-Type": "application/json"}
        with urlopen(Request(host + path, data=data, headers=headers or {}), timeout=timeout) as resp:
            return json.load(resp)

    with (work / "service.log").open("wb") as log:
        command = [str(binary), "serve", "--models", str(flash_models or models), "--out", str(work / "songs"),
                   "--port", str(port)]
        if flash_models:
            command.extend(["--model", "flash", "--backend", "mlx", "--lm-backend", "mlx", "--bits", "4", "--staged"])
        service = subprocess.Popen(command, env=env, stdout=log, stderr=log)
        verified = False
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if service.poll() is not None:
                    raise RuntimeError("Service exited before readiness")
                try:
                    info = call("/api/info", timeout=2)
                    if info.get("readiness") == "cold":
                        # Verify the actual listener belongs to our child before shutting it down.
                        listeners = subprocess.check_output(["/usr/sbin/lsof", "-nP", "-t", f"-iTCP:{port}",
                                                             "-sTCP:LISTEN"], text=True).split()
                        verified = str(service.pid) in listeners
                        if verified:
                            break
                except (OSError, subprocess.CalledProcessError):
                    pass
                time.sleep(.25)
            assert verified, "Own cold service never became ready"
            print("COLD_SERVICE_READY", service.pid, port, flush=True)
            report = call("/api/cover/setup", {"folder": str(models / "sheetsage2")}, timeout=90)
            assert report["ready"] and Path(report["python"]).resolve() == python.resolve(), report
            assert report["python_version"].startswith("3.13."), report
            print("REAL_MODEL_PRECHECK", {k: report.get(k) for k in
                  ("device", "torch", "transformers", "torchaudio", "python", "python_version")}, flush=True)
            resident = set()
            if flash_models:
                assert call("/api/model/wake", {})["accepted"]
                resident = wait_ready(call, service, "FLASH_INITIAL_WARMUP")
            song = call("/api/library/upload", fixture_audio(), {"X-Filename": "m1-transcription-test.wav",
                        "Content-Type": "application/octet-stream"}, timeout=90)
            key = song["id"]
            assert call("/api/sessions/" + key)["status"] == "complete"
            print("REAL_UPLOAD", key, flush=True)
            seen = False
            parked = False
            pressure = []
            start = time.monotonic()
            with ThreadPoolExecutor(max_workers=1) as ex:
                score = ex.submit(call, "/api/sessions/" + key + "/score", {}, None, 1800)
                while not score.done():
                    try:
                        info = call("/api/info", timeout=2)
                        if info.get("readiness") == "transcribing" and not seen:
                            seen = True
                            print("REAL_TRANSCRIPTION_LEASE_ACTIVE", flush=True)
                            try:
                                call("/api/model/wake", {}, timeout=5)
                            except HTTPError as err:
                                assert err.code == 400
                                print("MODEL_WAKE_BLOCKED", flush=True)
                            else:
                                raise AssertionError("Model wake was not blocked")
                        if flash_models and seen and not parked:
                            children = descendants(service.pid)
                            runner = {pid for pid, cmd in children.items()
                                      if "sheetsage2_runner.py" in cmd and "--audio" in cmd}
                            if runner:
                                assert not mlx_workers(children), "Flash worker remained alive during actual inference"
                                assert not resident.intersection(children), "Original resident worker not reaped"
                                parked = True
                                print("REAL_RESIDENT_WORKERS_PARKED", sorted(resident), sorted(runner), flush=True)
                        q = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                                           capture_output=True, text=True, timeout=3)
                        if q.returncode == 0 and q.stdout.strip().isdigit():
                            pressure.append(int(q.stdout.strip()))
                    except OSError:
                        pass
                    time.sleep(1)
                result = score.result()
            assert seen and result["source"] == "sheetsage2" and result["abc"].strip(), result
            assert abs(result["seconds"] - 8) < .001, result
            print("REAL_SCORE", {"seconds": result["seconds"], "chars": len(result["abc"]),
                  "transcribe_seconds": result.get("transcribe_seconds"), "request_seconds": round(time.monotonic() - start, 2),
                  "pressure_max": max(pressure) if pressure else None}, flush=True)
            cached = call("/api/sessions/" + key + "/score", {})
            assert cached["source"] == "song" and cached["abc"] == result["abc"], cached
            print("CACHED_SCORE_VERIFIED", flush=True)
            if flash_models:
                assert parked, "No actual model process handoff was observed"
                restored = wait_ready(call, service, "FLASH_RESTORE_WARMUP")
                assert not resident.intersection(restored), "Expected new workers after park"
                print("REAL_RESIDENT_WORKERS_RESTORED", sorted(restored), flush=True)
                verify_generation(call, service, binary, env, work)
            else:
                assert call("/api/info")["readiness"] == "cold"
        except BaseException as error:
            if isinstance(error, HTTPError):
                print("HTTP_ERROR", error.code, error.read().decode(errors="replace")[:2000], flush=True)
            log.flush()
            print("SERVICE_LOG_TAIL", (work / "service.log").read_text(errors="replace")[-6000:], flush=True)
            raise
        finally:
            if service.poll() is None:
                if verified:
                    try:
                        call("/api/shutdown", {}, timeout=10)
                    except OSError:
                        pass
                else:
                    service.terminate()
                try:
                    service.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    service.terminate()
                    service.wait(timeout=15)
            print("SERVICE_EXIT", service.returncode, flush=True)
            assert service.returncode == 0
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
    print("PORT_RELEASED", port, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "python", "models", "work-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--flash-models", type=Path,
                        help="Existing Flash model root; exercise actual resident models and generate afterwards")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="real-score-", dir=args.work_dir.resolve()) as tmp:
        accept(args.binary.resolve(), args.python.resolve(), args.models.resolve(), Path(tmp),
               args.flash_models.resolve() if args.flash_models else None)
    print("REAL_SCORE_TEST_CLEANED", flush=True)


if __name__ == "__main__":
    main()
