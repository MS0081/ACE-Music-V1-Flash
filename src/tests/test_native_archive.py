"""Install an isolated Mac CLI fixture from a local archive; no model or network setup."""

import hashlib
from pathlib import Path
import subprocess
import sys
import platform
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == "darwin" and platform.machine() == "arm64", "M1-Music archive support is Mac ARM64 only")
class NativeArchive(unittest.TestCase):
    def test_install_and_reject_bad_checksum(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "install directory"
            binary = root / "acemusic"
            binary.write_text(
                '#!/bin/sh\ncase "$*" in\n  --version) echo fixture ;;\n  *) exit 1 ;;\nesac\n',
                encoding="utf-8",
            )
            binary.chmod(0o755)
            extension = "*.tar.gz"

            dist = root / "dist"
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "src/tools/build_native_archive.py"),
                    "--binary",
                    str(binary),
                    "--out",
                    str(dist),
                ],
                check=True,
            )
            (archive,) = dist.glob(extension)
            checksum = dist / (archive.name + ".sha256")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertEqual(checksum.read_text().split(), [digest, archive.name])
            install = ["sh", str(ROOT / "src/tools/install.sh"), "--archive", str(archive), "--prefix", str(prefix)]
            subprocess.run(install, check=True)
            installed = prefix / binary.name
            self.assertEqual(installed.read_bytes(), binary.read_bytes())

            checksum.write_text("0" * 64 + "  " + archive.name, encoding="utf-8")
            bad = subprocess.run(install, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("checksum mismatch", bad.stderr.lower())
            self.assertEqual(installed.read_bytes(), binary.read_bytes())


    def test_rollback_restores_previous_verified_install(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix = root / "install directory"
            binary = root / "acemusic"
            installer = ["sh", str(ROOT / "src/tools/install.sh"), "--prefix", str(prefix)]
            first = b"#!/bin/sh\necho fixture-v1\n"
            second = b"#!/bin/sh\necho fixture-v2\n"
            for data in (first, second):
                binary.write_bytes(data)
                binary.chmod(0o755)
                dist = root / ("dist1" if data == first else "dist2")
                subprocess.run(
                    [sys.executable, str(ROOT / "src/tools/build_native_archive.py"),
                     "--binary", str(binary), "--out", str(dist)],
                    check=True,
                )
                (archive,) = dist.glob("*.tar.gz")
                subprocess.run([*installer, "--archive", str(archive)], check=True)
                self.assertEqual((prefix / "acemusic").read_bytes(), data)
            subprocess.run([*installer, "--rollback"], check=True)
            self.assertEqual((prefix / "acemusic").read_bytes(), first)
            self.assertEqual((prefix / "acemusic.previous").read_bytes(), second)

    def test_no_implicit_download_or_install(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory) / "must-not-be-created"
            result = subprocess.run(
                ["sh", str(ROOT / "src/tools/install.sh"), "--prefix", str(prefix)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("No automatic download", result.stderr)
            self.assertFalse(prefix.exists())
