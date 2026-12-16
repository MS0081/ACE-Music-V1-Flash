import tempfile
import unittest
from pathlib import Path

from tools.build_m1_runtime import mach_o
from tools.m1_uninstall import plan, remove, live_service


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

    def test_keep_media_removes_only_owned_data(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "M1-Music"
            for name in ("models", "outputs", "config", "runtime", "cache", "audiocpp"):
                (root / name).mkdir(parents=True)
                (root / name / "sample").write_text("test")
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
            self.assertFalse(root.exists())
            self.assertTrue((external / "keep").exists())

    def test_symlink_root_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            root = home / "M1-Music"
            root.symlink_to(home, target_is_directory=True)
            with self.assertRaises(SystemExit):
                plan(root, home, False)


if __name__ == "__main__":
    unittest.main()
