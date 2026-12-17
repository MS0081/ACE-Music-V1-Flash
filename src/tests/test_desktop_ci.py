"""Regressions for the native build matrix, including mixed and embedded changes."""

import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_desktop import engine_package, m1_bundle_plan
from tools.plan_desktop_ci import build_matrix, FULL, PACKAGES


class M1DMGPlanTest(unittest.TestCase):
    def test_macos_default_and_explicit_dmg_use_family_packager(self):
        target = "aarch64-apple-darwin"
        for choice in (None, "dmg", "app,dmg", "all"):
            with self.subTest(choice=choice):
                self.assertEqual(m1_bundle_plan(target, choice), ("app", True))

    def test_app_only_and_compile_only_do_not_make_dmg(self):
        target = "aarch64-apple-darwin"
        self.assertEqual(m1_bundle_plan(target, "app"), ("app", False))
        self.assertEqual(m1_bundle_plan(target, "dmg", True), (None, False))

    def test_non_mac_and_non_dmg_packaging_rejected(self):
        for target, bundles in (("x86_64-unknown-linux-gnu", "deb,rpm"), ("x86_64-pc-windows-msvc", "nsis"), ("x86_64-apple-darwin", "dmg"), ("aarch64-apple-darwin", "msi"), ("aarch64-apple-darwin", "dmg,appimage")):
            with self.subTest(target=target, bundles=bundles), self.assertRaises(ValueError):
                m1_bundle_plan(target, bundles)


class EnginePackageTest(unittest.TestCase):
    def test_only_apple_silicon_metal_engine_is_packaged(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "audiocpp_server").write_bytes(b"engine")
            for target in ("x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc", "x86_64-apple-darwin"):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    engine_package(root, root / "out", "bundled", target)
            self.assertFalse((root / "out").exists())
            path = engine_package(root, root / "out", "bundled", "aarch64-apple-darwin")
            data = json.loads(path.read_text())
            self.assertEqual(data["url"], "bundled:engine.gz")
            self.assertEqual(gzip.decompress((path.parent / f"audio-metal-arm64-{data['sha256']}.gz").read_bytes()), b"engine")

    def test_local_and_release_catalog_reference_the_same_independent_engine(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            binary = b"standalone test engine"
            (root / "audiocpp_server").write_bytes(binary)
            digest = hashlib.sha256(binary).hexdigest()
            output = root / "out"
            archive = output / f"audio-metal-arm64-{digest}.gz"
            local = json.loads(engine_package(root, output, None).read_text())
            data = archive.read_bytes()
            self.assertEqual(local["url"], archive.as_uri())
            self.assertEqual(gzip.decompress(data), binary)
            self.assertEqual(local["size"], len(data))
            self.assertEqual(local["binary_size"], len(binary))
            self.assertEqual(local["sha256"], digest)
            remote = "https://example.org/engines/"
            release = json.loads(engine_package(root, output, remote).read_text())
            self.assertEqual(release, {**local, "url": remote + archive.name})
            self.assertEqual(archive.read_bytes(), data)


def pull_request(*paths):
    matrix = build_matrix("pull_request", {}, "refs/pull/1/merge", paths)
    return {row["platform"]: set(row["tasks"]) for row in matrix["include"]}


class DesktopCI(unittest.TestCase):
    def test_docs_and_launcher(self):
        self.assertEqual(pull_request("README.md", "docs/site/index.html"), {})
        self.assertEqual(pull_request("src/desktop/launcher/strings.js"), {"macos": {"check-desktop"}})
        self.assertEqual(pull_request("src/tests/web/launch.test.cjs"), {"macos": {"check-desktop"}})

    def test_embedded_inputs_check_both_native_consumers(self):
        for path in (
            "src/web/app.js",
            "src/desktop/launcher/locale.js",
            "src/desktop/launcher/model-picker.css",
            "src/desktop/launcher/ace-step.png",
            "src/desktop/launcher/yue-mark.svg",
            "pyproject.toml",
            "skills/acemusic/references/cli.md",
        ):
            with self.subTest(path=path):
                tasks = pull_request(path)
                self.assertEqual(set(tasks), {"macos"})
                self.assertTrue(all(row == {"check-cli", "check-desktop"} for row in tasks.values()))

    def test_installers_alone_and_in_a_mixed_change(self):
        self.assertEqual(pull_request("src/tools/install.ps1"), {})
        tasks = pull_request("src/tools/install.sh", "src/desktop/src-tauri/src/main.rs")
        self.assertEqual(tasks, {"macos": {"check-desktop", "test-installer"}})

    def test_build_changes_run_checks_without_automatic_packaging(self):
        for path in ("src/tools/build_desktop.py", "src/tools/audiocpp/install.py"):
            self.assertEqual(pull_request(path), {"macos": {"check-desktop"}})
        self.assertEqual(pull_request(".github/workflows/desktop.yml"), {"macos": FULL - PACKAGES})
        rows = build_matrix("push", {}, "refs/heads/M1-music", ["src/tools/build_m1_runtime.py"])["include"]
        self.assertEqual(rows[0]["tasks"], ["check-desktop"])
        self.assertEqual(build_matrix("workflow_dispatch", {"inputs": {"product": "desktop"}}, "refs/heads/main")["include"], [])

    def test_platform_specific_changes(self):
        self.assertEqual(pull_request("src/crates/acemusic/src/daemon/windows_job.rs"), {})
        self.assertEqual(pull_request("src/desktop/src-tauri/tauri.linux.conf.json"), {})
        for path in ("src/tools/build_m1_runtime.py", "src/tools/package_m1_dmg.sh", "src/tests/test_m1_runtime.py"):
            self.assertEqual(pull_request(path), {"macos": {"check-desktop"}})

    def test_manual_cli_has_no_desktop_steps(self):
        event = {"inputs": {"product": "cli"}}
        rows = build_matrix("workflow_dispatch", event, "refs/heads/M1-music")["include"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["platform"], "macos")
        self.assertEqual(rows[0]["tasks"], ["package-cli"])

    def test_manual_and_tag_plans_never_schedule_non_mac_formats(self):
        for platform in ("windows", "linux"):
            event = {"inputs": {"platform": platform, "product": "desktop"}}
            self.assertEqual(build_matrix("workflow_dispatch", event, "refs/heads/M1-music")["include"], [])
        row = build_matrix("workflow_dispatch", {"inputs": {"product": "desktop", "full_formats": "true", "offline_webview": "true"}}, "refs/heads/M1-music")["include"][0]
        self.assertEqual((row["target"], row["os"], row["bundles"], row["offline"]), ("aarch64-apple-darwin", "macos-26", "dmg", False))
        rows = build_matrix("push", {}, "refs/tags/v1")["include"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]["tasks"]), FULL - PACKAGES)
