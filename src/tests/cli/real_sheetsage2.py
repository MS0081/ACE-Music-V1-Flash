"""Opt-in real Mac score acceptance using already downloaded, pinned noncommercial weights.

No downloads, package installation, user library writes or generation model startup.
Pass the existing binary, interpreter and model root explicitly.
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


def accept(binary, python, models, work):
    if not all((models / "sheetsage2" / folder / "model.safetensors").is_file()
               for folder in ("SheetSage2", "MERT-v2-FullSong")):
        raise ValueError("Both pinned, licensed model weights must already be present")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = f"http://127.0.0.1:{port}"
    env = dict(os.environ, ACEMUSIC_PYTHON=str(python), ACEMUSIC_HOST=host,
               ACEMUSIC_DEFER_MODELS="1", XDG_CONFIG_HOME=str(work / "config"),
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
        service = subprocess.Popen([str(binary), "serve", "--models", str(models), "--out", str(work / "songs"),
                                    "--port", str(port)], env=env, stdout=log, stderr=log)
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
            song = call("/api/library/upload", fixture_audio(), {"X-Filename": "m1-transcription-test.wav",
                        "Content-Type": "application/octet-stream"}, timeout=90)
            key = song["id"]
            assert call("/api/sessions/" + key)["status"] == "complete"
            print("REAL_UPLOAD", key, flush=True)
            seen = False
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
            assert call("/api/info")["readiness"] == "cold"
            print("CACHED_SCORE_VERIFIED", flush=True)
        except BaseException:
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
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="real-score-", dir=args.work_dir.resolve()) as tmp:
        accept(args.binary.resolve(), args.python.resolve(), args.models.resolve(), Path(tmp))
    print("REAL_SCORE_TEST_CLEANED", flush=True)


if __name__ == "__main__":
    main()
