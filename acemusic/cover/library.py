"""Covers: songs uploaded to the library, and their musical scores from SheetSage2.

SheetSage2 (``m-a-p/SheetSage2``, CC BY-NC 4.0) is an optional local model.
M1-Music uses its own Python 3.13 runtime for transcription, without a second environment.
"""

from fractions import Fraction
import io
import json
import platform
import shutil
import subprocess
import sys
from time import monotonic
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np
from scipy.signal import resample_poly
import soundfile

from .. import settings
from ..host.encoding import child_environment
from ..host.tools import tool_path
from ..timeline import SAMPLE_RATE

RUNNER = Path(__file__).with_name("sheetsage2_runner.py")


def read_tags(data: bytes) -> dict:
    """Title, description and lyrics written in an audio file's own tags; missing ones are empty.

    tinytag reads ID3, MP4, Vorbis/FLAC, Opus, WAV and AIFF tags from the bytes themselves, so a
    file whose extension does not match its container still works. Lyrics are the "lyrics" tag
    (MP4, Vorbis) or ID3's unsynchronised lyrics frame ("uslt"); the description is the comment.
    """
    from tinytag import TinyTag

    try:
        tag = TinyTag.get(file_obj=io.BytesIO(data))
    except Exception:
        return {"title": "", "caption": "", "lyrics": ""}

    def first(*values):
        for value in values:
            value = value[0] if isinstance(value, list) and value else value
            if isinstance(value, str) and value.strip():
                return value.replace("\r\n", "\n").replace("\r", "\n").strip()
        return ""

    other = tag.other or {}
    return {
        "title": first(tag.title),
        "caption": first(tag.comment, other.get("description")),
        "lyrics": first(other.get("lyrics"), other.get("uslt")),
    }


def decode_audio(data: bytes) -> np.ndarray:
    """An uploaded audio file as 48 kHz stereo float32, the form the player streams.

    libsndfile reads WAV, FLAC, MP3 and Ogg. macOS AudioToolbox handles M4A/AAC
    through the built-in afconvert; other supported formats can fall back to FFmpeg.
    """
    try:
        audio, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
    except soundfile.LibsndfileError:
        # Files, not pipes: an M4A keeps its index at the end. Use Apple's
        # native decoder first, without PATH or a separate user installation.
        with TemporaryDirectory() as temp:
            source, decoded = Path(temp) / "upload", Path(temp) / "upload.wav"
            source.write_bytes(data)
            converted = False
            if platform.system() == "Darwin":
                try:
                    done = subprocess.run(
                        ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEF32", str(source), str(decoded)],
                        capture_output=True, timeout=120,
                    )
                    converted = done.returncode == 0 and decoded.is_file()
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if not converted:
                ffmpeg = shutil.which("ffmpeg", path=tool_path())
                if not ffmpeg:
                    if platform.system() == "Darwin":
                        raise ValueError("The file could not be read as audio")
                    raise ValueError("This audio format needs FFmpeg; install it, or upload WAV, FLAC or MP3")
                decoded.unlink(missing_ok=True)
                try:
                    done = subprocess.run(
                        [ffmpeg, "-v", "error", "-nostdin", "-i", str(source), "-vn", str(decoded)],
                        capture_output=True, timeout=120,
                    )
                except (OSError, subprocess.TimeoutExpired) as error:
                    raise ValueError("The file could not be read as audio") from error
                if done.returncode != 0:
                    raise ValueError("The file could not be read as audio")
            audio, rate = soundfile.read(str(decoded), dtype="float32", always_2d=True)
    if not len(audio):
        raise ValueError("The audio file is empty")
    audio = np.repeat(audio, 2, axis=1) if audio.shape[1] == 1 else audio[:, :2]
    if rate != SAMPLE_RATE:
        ratio = Fraction(SAMPLE_RATE, rate).limit_denominator(1000)
        audio = resample_poly(audio, ratio.numerator, ratio.denominator, axis=0).astype(np.float32)
    return np.ascontiguousarray(audio, dtype=np.float32)


class NotInstalled(ValueError):
    """SheetSage2 has not been installed, or its folder does not work."""


def environment_python(folder: Path) -> Path:
    """The current engine's Python, never an interpreter in the model folder."""
    return Path(sys.executable)


def _run_cancellable(command, options, timeout, cancel):
    """Drain both pipes while checking service shutdown; always reap the child."""
    if cancel.is_set():
        raise RuntimeError("SheetSage2 cancelled because the service is shutting down")
    deadline = monotonic() + timeout
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options) as child:
        try:
            while True:
                if cancel.is_set():
                    raise RuntimeError("SheetSage2 cancelled because the service is shutting down")
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                try:
                    stdout, stderr = child.communicate(timeout=min(0.5, remaining))
                    return subprocess.CompletedProcess(command, child.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate()


class SheetSage2:
    """The user's SheetSage2 installation: where it is, whether it works, and transcription."""

    def __init__(self):
        self.lock = Lock()  # one transcription at a time
        self.checked = None  # the last check of the saved folder

    def folder(self):
        value = settings.saved().get("sheetsage2")
        return Path(value) if value else None

    def run(self, folder: Path, *arguments, cancel=None):
        """Run the runner in the same Python environment as M1-Music."""
        python = environment_python(folder)
        if not python.is_file():
            raise ValueError("M1-Music requires its existing Python 3.13 runtime")
        with TemporaryDirectory() as temp:
            result = Path(temp) / "result.json"
            command = [str(python), "-I", "-B", str(RUNNER), "--root", str(folder), "--result", str(result), *arguments]
            options = dict(
                text=True, encoding="utf-8", errors="replace",
                env=dict(child_environment(), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"),
            )
            timeout = 90 if "--check" in arguments else 1800
            try:
                if cancel is None:
                    done = subprocess.run(command, capture_output=True, timeout=timeout, **options)
                else:
                    done = _run_cancellable(command, options, timeout, cancel)
            except subprocess.TimeoutExpired as error:
                raise RuntimeError("SheetSage2 transcription timed out") from error
            if done.returncode != 0 or not result.is_file():
                # The last lines of SheetSage2's own error are what the user needs to see.
                lines = (done.stderr or done.stdout).strip().splitlines()
                raise RuntimeError("SheetSage2: " + " ".join(lines[-3:]) if lines else "SheetSage2 did not start")
            return json.loads(result.read_text(encoding="utf-8"))

    def status(self):
        """What the page shows: the saved folder and the result of checking it."""
        folder = self.folder()
        if folder is None:
            return {"ready": False, "folder": None, "python": None}
        if self.checked is None or self.checked.get("folder") != str(folder):
            self.check(folder)
        return self.checked

    def check(self, folder: Path):
        """Check a folder by running the runner in it, and remember the folder when it works."""
        folder = folder.expanduser().resolve()
        state = {"folder": str(folder), "python": str(environment_python(folder))}
        try:
            report = self.run(folder, "--check")
            state.update(report, ready=bool(report.get("ok")))
            if not state["ready"]:
                state["error"] = "Missing " + ", ".join(report.get("missing", []))
        except (ValueError, RuntimeError, OSError) as error:
            state.update(ready=False, error=str(error))
        if state["ready"]:
            settings.update(sheetsage2=str(folder))
        self.checked = state
        return state

    def transcribe(self, audio: Path, out: Path):
        """Score of one song: ``{"abc", "seconds", "warnings", ...}``."""
        folder = self.folder()
        if folder is None or not self.status().get("ready"):
            raise NotInstalled("Install SheetSage2 first")
        with self.lock:
            result = self.run(folder, "--audio", str(audio), "--out", str(out))
        if result.get("abc_error") or not result.get("abc"):
            raise ValueError(f"SheetSage2 wrote no score: {result.get('abc_error') or 'no ABC'}")
        return result
