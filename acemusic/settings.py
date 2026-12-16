"""What the user has chosen: where the models are, where generated audio is kept, and where
SheetSage2 is installed for covers.

Saved in ``~/.config/acemusic/settings.json``. A command-line option wins over the
saved value, and the saved value over the default inside this repository.
"""

import json
import os
import tempfile
from pathlib import Path

if os.name == "posix":
    import fcntl

_M1_ROOT = os.environ.get("M1_MUSIC_DATA_DIR")
CONFIG = (Path(_M1_ROOT) / "config" if _M1_ROOT else Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "acemusic")
FILE = CONFIG / "settings.json"
REPOSITORY = Path(__file__).parents[1]
DATA = Path(_M1_ROOT) if _M1_ROOT else Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "acemusic"
# Source checkouts keep their defaults; wheels keep user data outside site-packages.
ROOT = REPOSITORY if not _M1_ROOT and (REPOSITORY / "pyproject.toml").is_file() else DATA
DEFAULTS = {"models": ROOT / "models", "audio": ROOT / "outputs"}


def directory(name):
    """The saved directory called ``name`` (``models`` or ``audio``), or its default."""
    values = saved()
    return Path(values[name]) if values.get(name) else DEFAULTS[name]


def saved():
    """Everything in the settings file."""
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.is_file() else {}


def update(**values):
    """Change some settings and keep the others."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    # Match Rust's settings.lock flock on macOS. Keep the entire read/modify/write
    # transaction under that lock; readers always see an atomic replacement.
    with FILE.with_suffix(".lock").open("a+b") as lock:
        if os.name == "posix":
            fcntl.flock(lock, fcntl.LOCK_EX)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=FILE.parent, prefix="settings-", suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                json.dump({**saved(), **values}, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            os.replace(temporary, FILE)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def save(models, audio):
    """Remember both directories for the next start."""
    update(models=str(models), audio=str(audio))
