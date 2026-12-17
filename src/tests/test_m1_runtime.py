import os
import json
import subprocess
import sys
import tempfile
import threading
import wave
from unittest.mock import patch
import unittest
from pathlib import Path

from tools.build_m1_runtime import mach_o, prune_foreign_runtime, source_digest, verify_macos_files
from tools.m1_uninstall import plan, remove, live_service, owned_custom_root, MARKER, PRODUCT_ID, main


class PrivateRuntimeTest(unittest.TestCase):
    def test_macho_detection_does_not_follow_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "native"
            binary.write_bytes(bytes.fromhex("cffaedfe"))
            link = root / "link"
            link.symlink_to(binary)
            self.assertTrue(mach_o(binary))
            self.assertFalse(mach_o(link))

    def test_native_minimum_cannot_be_understated(self):
        with patch("tools.build_m1_runtime.subprocess.check_output", return_value="    minos 26.2\n"):
            with self.assertRaisesRegex(SystemExit, "newer macOS"):
                verify_macos_files([Path("libmlx.dylib")], "15.0")
            verify_macos_files([Path("libmlx.dylib")], "26.2")

    def test_keep_media_removes_only_owned_data(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "M1-Music"
            for name in ("models", "outputs", "config", "runtime", "cache", "audiocpp"):
                (root / name).mkdir(parents=True)
                (root / name / "sample").write_text("test")
            (root / "unrelated.txt").write_text("user data")
            external = home / "unrelated"
            external.mkdir()
            (external / "keep").write_text("user data")
            (root / "cache" / "link").symlink_to(external, target_is_directory=True)
            self.assertFalse(live_service(root))
            for path in plan(root, home, True):
                remove(path)
            self.assertTrue((root / "models/sample").exists())
            self.assertTrue((root / "outputs/sample").exists())
            self.assertTrue((external / "keep").exists())
            self.assertFalse((root / "cache").exists())
            for path in plan(root, home, False):
                remove(path)
            self.assertTrue((root / "unrelated.txt").exists())
            self.assertFalse((root / "models").exists())
            self.assertFalse((root / "outputs").exists())
            self.assertTrue((external / "keep").exists())

    def test_runtime_pruning_is_scoped_to_windows_only_templates(self):
        with tempfile.TemporaryDirectory() as directory:
            python = Path(directory)
            site = python / "lib/python3.13/site-packages"
            files = [site/"pip/launcher.exe", site/"_sounddevice_data/portaudio-binaries/windows.dll",
                     site/"unrelated/keep.exe", site/"pip/linux.so", python/"lib/python3.13/venv/Activate.ps1"]
            for path in files:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture")
            self.assertEqual(len(prune_foreign_runtime(python)), 3)
            self.assertTrue(files[2].exists() and files[3].exists())

    def test_source_fingerprint_changes_when_business_code_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/"acemusic").mkdir()
            for path in (root/"pyproject.toml", root/"LICENSE", root/"acemusic/settings.py"):
                path.write_text("initial")
            before = source_digest(root)
            (root/"acemusic/settings.py").write_text("changed")
            self.assertNotEqual(source_digest(root), before)

    @unittest.skipUnless(sys.platform == "darwin", "Requires Apple AudioToolbox and POSIX flock")
    def test_native_m4a_decode_without_ffmpeg_and_concurrent_settings(self):
        from acemusic.cover.library import decode_audio
        from acemusic import settings
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            wav, m4a = root/"test.wav", root/"test.m4a"
            with wave.open(str(wav), "wb") as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(48000)
                stream.writeframes(b"\x00\x00"*4800)
            subprocess.run(["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", str(wav), str(m4a)],
                           check=True, capture_output=True)
            with patch("acemusic.cover.library.tool_path", return_value="/usr/bin:/bin"):
                self.assertEqual(decode_audio(wav.read_bytes()).shape, (4800, 2))
                self.assertEqual(decode_audio(m4a.read_bytes()).shape, (4800, 2))
            with patch.object(settings, "FILE", root/"config/settings.json"):
                threads = [threading.Thread(target=settings.update, kwargs={f"key{i}":i}) for i in range(40)]
                for thread in threads: thread.start()
                for thread in threads: thread.join()
                self.assertEqual(settings.saved(), {f"key{i}":i for i in range(40)})

    def test_custom_root_uninstall_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            custom = root / "custom"
            custom.mkdir()
            (custom/"keep").write_text("user data")
            script = Path(__file__).resolve().parents[1]/"tools/m1_uninstall.py"
            result = subprocess.run([sys.executable, str(script), "--all", "--apply"],
                env=dict(os.environ, HOME=directory, M1_MUSIC_DATA_DIR=str(custom)), text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Automatic deletion is disabled", result.stdout)
            self.assertTrue((custom/"keep").exists())

    def test_owned_custom_root_preserves_unrelated_files_and_linked_parent(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            root = home / "custom"
            root.mkdir()
            st = root.stat()
            marker = {"product": PRODUCT_ID, "schema": 1, "root": str(root),
                      "device": st.st_dev, "inode": st.st_ino}
            (root / MARKER).write_text(json.dumps(marker))
            self.assertTrue(owned_custom_root(root))
            other = home / "other"
            other.mkdir()
            (other / MARKER).write_text(json.dumps(marker))
            self.assertFalse(owned_custom_root(other))
            (other / "models").mkdir()
            (other / "models/keep").write_text("user data")
            (root / "data").symlink_to(other, target_is_directory=True)
            (root / "cache").mkdir()
            (root / "models").mkdir()
            (root / "keep").write_text("user data")
            with (patch.dict(os.environ, {"M1_MUSIC_DATA_DIR": str(root)}),
                  patch("tools.m1_uninstall.Path.home", return_value=home),
                  patch("tools.m1_uninstall.subprocess.check_output", return_value=""),
                  patch("builtins.input", return_value="KEEP MEDIA"),
                  patch.object(sys, "argv", ["uninstall", "--keep-media", "--apply"])):
                main()
            self.assertTrue(owned_custom_root(root))
            self.assertFalse((root / "cache").exists())
            self.assertTrue((root / "models").exists())
            with (patch.dict(os.environ, {"M1_MUSIC_DATA_DIR": str(root)}),
                  patch("tools.m1_uninstall.Path.home", return_value=home),
                  patch("tools.m1_uninstall.subprocess.check_output", return_value=""),
                  patch("builtins.input", return_value="DELETE M1-MUSIC DATA"),
                  patch.object(sys, "argv", ["uninstall", "--all", "--apply"])):
                main()
            self.assertFalse((root / MARKER).exists())
            self.assertFalse((root / "models").exists())
            self.assertTrue((root / "keep").exists())
            self.assertTrue((other / "models/keep").exists())

    def test_symlink_root_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "M1-Music"
            root.symlink_to(home, target_is_directory=True)
            with self.assertRaises(SystemExit):
                plan(root, home, False)


if __name__ == "__main__":
    unittest.main()
