"""M1-Music data removal; quit M1-Music first, then drag the app to Trash."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

OWNED = ("config", "runtime", "cache", "audiocpp")
PRODUCT_ID = "com.braindumplabs.m1music"

def live_service(root):
    try:
        state = json.loads((root / "config/service.json").read_text())
        pid = int(state["pid"])
        if pid <= 1:
            return False
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except FileNotFoundError:
        return False
    except (PermissionError, ValueError, TypeError, KeyError, OSError):
        return True  # fail closed if a state file is present but cannot be checked

def plan(root, home, keep_media):
    if root.is_symlink():
        raise SystemExit("Refusing to follow a symlink for the application data root")
    paths = [root / name for name in OWNED] if keep_media else [root]
    for relative in ("Library/Application Support", "Library/Caches", "Library/WebKit", "Library/HTTPStorages", "Library/Logs", "Library/Saved Application State"):
        paths.append(home / relative / (PRODUCT_ID + (".savedState" if relative.endswith("State") else "")))
    paths.append(home / "Library/Preferences" / (PRODUCT_ID + ".plist"))
    return paths

def remove(path):
    # Unlink symlinks only; never descend into a linked directory.
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep-media", action="store_true", help="Remove app environment, engine, settings and cache; keep models and songs")
    mode.add_argument("--all", action="store_true", help="Remove all app-owned data, including default models and songs")
    parser.add_argument("--apply", action="store_true", help="Actually remove listed paths; otherwise preview only")
    args = parser.parse_args()
    home = Path.home()
    default_root = home / "Library/Application Support/M1-Music"
    root = Path(os.environ.get("M1_MUSIC_DATA_DIR", str(default_root)))
    if not root.is_absolute():
        raise SystemExit("M1_MUSIC_DATA_DIR must be absolute")
    if root != default_root:
        print(f"Custom M1-Music data root: {root}")
        print("Custom directories may contain unrelated user files. Automatic deletion is disabled for this root.")
        print("No files removed. Review the custom data directory manually.")
        if args.apply:
            raise SystemExit(1)
        return
    paths = plan(root, home, args.keep_media)
    print("Only these app-owned paths can be removed; custom external model/music folders are never removed:")
    for path in paths:
        print(path)
    if not args.apply:
        print("Preview only. No files removed.")
        return
    desktop = any(Path(line.strip()).name == "acemusic-desktop" for line in subprocess.check_output(["ps", "-axo", "comm="], text=True).splitlines())
    if desktop or live_service(root):
        raise SystemExit("M1-Music desktop or service may still be running. Quit/stop it first.")
    phrase = "DELETE M1-MUSIC DATA" if args.all else "KEEP MEDIA"
    if input(f"Enter {phrase} to confirm: ") != phrase:
        raise SystemExit("Cancelled. No files removed.")
    for path in paths:
        remove(path)
    print("App-owned data removal finished. Drag M1-Music.app to Trash to remove its embedded runtime.")

if __name__ == "__main__":
    main()
