"""Preview or remove only verified M1-Music app-owned data after the app is stopped."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

OWNED = ("config", "runtime", "cache", "audiocpp")
MEDIA = ("models", "outputs", "data/models", "data/outputs")
PRODUCT_ID = "com.braindumplabs.m1music"
MARKER = ".m1-music-owner.json"


def owned_custom_root(root):
    """Require a matching product marker bound to the original directory identity."""
    try:
        marker = root / MARKER
        if root.is_symlink() or marker.is_symlink():
            return False
        real = root.resolve(strict=True)
        st = real.stat()
        data = json.loads(marker.read_text(encoding="utf-8"))
        return data == {
            "product": PRODUCT_ID, "schema": 1, "root": str(real),
            "device": st.st_dev, "inode": st.st_ino,
        }
    except (OSError, ValueError, TypeError):
        return False


def live_service(root):
    try:
        state = json.loads((root / "config/service.json").read_text())
        pid = int(state["pid"])
        if pid <= 1:
            return False
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, FileNotFoundError):
        return False
    except (PermissionError, ValueError, TypeError, KeyError, OSError):
        return True


def safe_parent(path):
    # No linked parent (including a legacy data/ link) may lead to external files.
    return path.parent.resolve() == path.parent


def plan(root, home, keep_media):
    if root.is_symlink():
        raise SystemExit("Refusing to follow a symlink for the application data root")
    root, home = root.resolve(), home.resolve()
    paths = [root / name for name in OWNED + (() if keep_media else MEDIA)]
    for relative in ("Library/Application Support", "Library/Caches", "Library/WebKit",
                     "Library/HTTPStorages", "Library/Logs", "Library/Saved Application State"):
        paths.append(home / relative / (PRODUCT_ID + (".savedState" if relative.endswith("State") else "")))
    paths.append(home / "Library/Preferences" / (PRODUCT_ID + ".plist"))
    # Do not traverse a symlinked parent; leaf links can be unlinked safely.
    return [path for path in paths if safe_parent(path)]


def remove(path):
    if not safe_parent(path):
        raise SystemExit(f"Refusing to follow a linked parent: {path}")
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep-media", action="store_true", help="Remove app environment, engine, settings and cache; keep models and songs")
    mode.add_argument("--all", action="store_true", help="Remove app-owned default model and song folders too")
    parser.add_argument("--apply", action="store_true", help="Actually remove listed paths; otherwise preview only")
    args = parser.parse_args()
    home = Path.home().resolve()
    default_root = home / "Library/Application Support/M1-Music"
    raw = Path(os.environ.get("M1_MUSIC_DATA_DIR", str(default_root)))
    if not raw.is_absolute() or ".." in raw.parts or raw.is_symlink():
        raise SystemExit("M1_MUSIC_DATA_DIR must be an absolute non-symlink directory without parent traversal")
    root = raw.resolve()
    if root == home or root in home.parents:
        raise SystemExit("Refusing the home directory or one of its ancestors")
    custom = root != default_root
    if custom and not owned_custom_root(root):
        print(f"Custom M1-Music data root: {root}")
        print("Automatic deletion is disabled: no matching M1-Music ownership marker.")
        print("No files removed. Review this legacy or unrelated directory manually.")
        if args.apply:
            raise SystemExit(1)
        return
    paths = plan(root, home, args.keep_media)
    # Never delete external custom model/music paths or unknown files in the data root.
    print("Only these app-owned paths can be removed:")
    for path in paths:
        print(path)
    print("Unknown files, external model/music folders, and linked parent directories are preserved.")
    if not args.apply:
        print("Preview only. No files removed.")
        return
    desktop = any(Path(line.strip()).name == "acemusic-desktop" for line in subprocess.check_output(["ps", "-axo", "comm="], text=True).splitlines())
    if desktop or live_service(root):
        raise SystemExit("M1-Music desktop or service may still be running. Quit/stop it first.")
    phrase = "DELETE M1-MUSIC DATA" if args.all else "KEEP MEDIA"
    if input(f"Enter {phrase} to confirm: ") != phrase:
        raise SystemExit("Cancelled. No files removed.")
    if raw.resolve() != root or raw.is_symlink() or (custom and not owned_custom_root(root)):
        raise SystemExit("Data root identity changed; no files removed.")
    for path in paths:
        remove(path)
    if args.all:
        # Remove only now-empty directories. Unrelated files in the root stay put.
        if owned_custom_root(root):
            remove(root / MARKER)
        for empty in (root / "data", root):
            if not empty.is_symlink() and empty.is_dir():
                try:
                    empty.rmdir()
                except OSError:
                    pass
    print("App-owned data removal finished. Drag M1-Music.app to Trash to remove its embedded runtime.")


if __name__ == "__main__":
    main()
