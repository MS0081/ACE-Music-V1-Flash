# M1-Music clean rebuild status

- Fresh upstream baseline: `929bfb7546387d5b4a5ef3135612af0c768a3977` (ACE Music v0.3.1 era).
- Previous product code is not the current source baseline; its Git history is retained for recovery and review.
- Product target is Apple Silicon ARM64, supported minimum OS requirement macOS 15.0. This is a fixed acceptance requirement, not a verified deployment target.
- Initial changes: M1-Music Tauri identity, previously approved product icon assets, native Mac-only build preflight, independent update endpoint with key absent and channel disabled. Upstream release/packaging instructions are reference only. Installable packaging is deliberately blocked pending acceptance.
- Pending: isolate all application/service/data/download paths and runtime; adapt Mac MLX/MPS/Metal paths, remove non-Mac-only code/dependencies after dependency review, brand all UI and CLI surfaces while retaining legal attribution, select official v0.3.1 features, validate complete functions, real macOS 15 and current M1 hardware, packaging, upgrade/persistence and Developer ID signing/notarization. No feature acceptance or release is claimed.
- Changed upstream files: AGENTS.md, README.md, src/tools/build_desktop.py, src/crates/acemusic/src/update.rs, src/desktop/src-tauri/src/{main.rs,update.rs}, src/desktop/src-tauri/tauri.conf.json, product icon PNG and ICNS. All other upstream source and license files stay intact in this initial pass.
