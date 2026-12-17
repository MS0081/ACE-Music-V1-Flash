# M1-Music family artwork

M1-Music follows the original M1 family standard documented by M1-TTS. The two 1024px transparent masters are in src/desktop/src-tauri/icons: m1-music-app.png and m1-music-installer.png. They adapt the existing M1-TTS masters (source revision a7a000dd19b49787260d890d1362accad482d04c), changing only the product-name bands. The M1 mark, neon frame, orbit, waveform and installer box/download arrow remain from the family artwork. The adapted renderer, src/tools/generate_m1_music_icons.swift, retains the original attribution.

Original M1-TTS app master SHA-256: abc8628d271a9fcb80577e3f717fdb37c67d3f43cc74073ea93c6b1e8fcd9d81. Original installer ICNS SHA-256: 24058c13deede90cae4d73e23a431cfe07e3c529035ac85f8063e8b5b669462b. Extract its 1024px PNG with iconutil before running the renderer. Generate and verify the native derivatives using src/tools/build_m1_icons.sh --write or --check. The Tauri icon.png, icon.icns and icon.ico are derivatives of the app master; m1-music-installer.icns is the volume artwork.

The app bundle name and previously selected bundle identifier are set in tauri.conf.json. On macOS, src/tools/build_desktop.py routes the default or explicit DMG request through src/tools/package_m1_dmg.sh after building the app. This produces the M1 family disk image: only M1-Music.app and Applications are visible, with .VolumeIcon.icns and Finder custom-volume-icon flag. It validates the input app's identity, icon and signature before copying and repeats icon/signature checks after mounting the compressed DMG. The icon belongs to the mounted volume; Finder's unmounted .dmg file icon is not guaranteed.

The packager creates a local candidate, not a signed/notarized public installer. Developer ID signing, notarization, release validation, and update signing remain distinct release tasks. It never overwrites a preexisting DMG. Do not install a fixture package.

## M1 standalone Apple Silicon runtime
The M1 app requires an embedded, locked Python distribution rather than automatically provisioning runtime packages on first start. Prepare it with the source-pinned uv and existing managed CPython 3.13:
```sh
python3.13 src/tools/build_m1_runtime.py prepare --stage target/m1-embedded-runtime --uv "$HOME/.local/bin/uv"
python3.13 src/tools/build_desktop.py --target aarch64-apple-darwin --m1-runtime-dir target/m1-embedded-runtime --audiocpp-dir target/m1-engine-official-arm64 --audiocpp-bundled --bundles dmg
```
For a changed dependency lock or interrupted update, repeat the first command with `--update`; the pending receipt blocks embedding until successful verification. Do not create another runtime directory. The stage must be a direct child of the project target directory. Prepare and embed exclusively lock that stage; an interrupted update cannot be embedded.

The first command assembles the native Python and locked MLX, audio.cpp helpers and Mac-compatible Torch/Diffusers and SheetSage2 extras, builds the current business package wheel, checks imports and does not download model weights. The second inserts the runtime into the actual app, signs native code and verifies the complete bundle before packaging. Local ad-hoc candidates only; public hardened-runtime signing, notarization and signed updater artifacts must be performed after embedding and are not enabled by this path.

The installed app never installs Python or accepts a shell interpreter. Its defaults are isolated under `~/Library/Application Support/M1-Music`; the M1-specific loopback port range and instance identity prevent connecting to upstream ACE. Development source checkouts keep their existing behavior. Model weights and exported user music remain outside the signed bundle. To preview cleanup after quitting the app, invoke its embedded Python:
```sh
"/Applications/M1-Music.app/Contents/Resources/m1-runtime/python/bin/python3.13" -I -B "/Applications/M1-Music.app/Contents/Resources/m1-runtime/m1_uninstall.py" --keep-media
```
Use `--apply` only after reviewing the list and confirming the typed phrase. Choose `--all` instead to remove the explicit app-owned model and song directories. Unknown files and external folders are preserved. For a custom data root, set the same absolute `M1_MUSIC_DATA_DIR` used by the installed app. Only a new or empty dedicated directory is claimed at actual startup/setup; its product marker binds it to the original directory identity. Legacy nonempty custom roots without a matching marker are preview-only and require manual review. No symlinked parent is traversed. Drag the app to Trash separately to remove the embedded runtime.
