"""M1-Music rebuild preflight and configuration checks; no Mac runtime or Rust execution."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from tools import build_desktop

ROOT = Path(__file__).resolve().parents[2]


def options(**overrides):
    base = dict(target=None, online_webview=False, windows_sign_command=None,
                bundles=None, stage_only=True, no_bundle=False)
    return SimpleNamespace(**(base | overrides))


class RebuildGateTests(unittest.TestCase):
    def test_only_native_arm64_macos(self):
        self.assertEqual(build_desktop.m1_preflight(options(), {}, "Darwin", "arm64"),
                         "aarch64-apple-darwin")
        for target in ("x86_64-apple-darwin", "x86_64-unknown-linux-gnu", "x86_64-pc-windows-msvc"):
            with self.assertRaises(ValueError):
                build_desktop.m1_preflight(options(target=target), {}, "Darwin", "arm64")
        for system, machine in (("Linux", "aarch64"), ("Darwin", "x86_64"), ("Windows", "ARM64")):
            with self.assertRaises(ValueError):
                build_desktop.m1_preflight(options(), {}, system, machine)

    def test_windows_options_and_unverified_bundle_are_blocked(self):
        for args in (options(online_webview=True), options(windows_sign_command="sign"),
                     options(bundles="rpm"), options(stage_only=False)):
            with self.assertRaises(ValueError):
                build_desktop.m1_preflight(args, {}, "Darwin", "arm64")
        self.assertEqual(build_desktop.m1_preflight(options(stage_only=False, no_bundle=True), {}, "Darwin", "arm64"),
                         "aarch64-apple-darwin")

    def test_no_inherited_updater_signing(self):
        for key in ("TAURI_SIGNING_PRIVATE_KEY", "TAURI_SIGNING_PRIVATE_KEY_PASSWORD"):
            with self.assertRaises(ValueError):
                build_desktop.m1_preflight(options(), {key: "fixture"}, "Darwin", "arm64")

    def test_product_configuration_is_unpublishable(self):
        config = json.loads((ROOT / "src/desktop/src-tauri/tauri.conf.json").read_text())
        self.assertEqual(config["productName"], "M1-Music")
        self.assertEqual(config["identifier"], "com.braindumplabs.m1music")
        self.assertFalse(config["bundle"]["active"])
        self.assertEqual(config["bundle"]["targets"], ["dmg"])
        self.assertEqual(config["bundle"]["macOS"]["minimumSystemVersion"], "15.0")
        self.assertFalse(config["bundle"]["createUpdaterArtifacts"])
        self.assertEqual(config["plugins"]["updater"]["pubkey"], "")
        self.assertEqual(config["plugins"]["updater"]["endpoints"],
                         ["https://github.com/MS0081/ACE-Music-V1-Flash/releases/latest/download/latest.json"])

    def test_rust_update_gates_are_present_static(self):
        cli = (ROOT / "src/crates/acemusic/src/update.rs").read_text()
        desktop = (ROOT / "src/desktop/src-tauri/src/update.rs").read_text()
        app = (ROOT / "src/desktop/src-tauri/src/main.rs").read_text()
        self.assertIn("pub const READY: bool = false;", cli)
        self.assertNotIn('std::env::var("ACEMUSIC_UPDATE_URL")', cli)
        self.assertIn('pub fn latest() -> Result<Found> {\n    if !READY', cli)
        self.assertIn("if !acemusic::update::READY", desktop)
        self.assertNotIn(".plugin(tauri_plugin_updater::Builder::new().build())", app)


if __name__ == "__main__":
    unittest.main()
