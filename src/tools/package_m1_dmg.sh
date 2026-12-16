#!/bin/bash
# Local M1 family drag-to-Applications disk image, from an already signed app.
# This script does not Developer-ID sign, notarize, publish, or execute the app.
set -euo pipefail
[ "$#" = 2 ] || { echo "Usage: package_m1_dmg.sh /path/M1-Music.app /path/output.dmg" >&2; exit 2; }
root="$(cd "$(dirname "$0")/../.." && pwd)"
app="$1"
output="$2"
icons="$root/src/desktop/src-tauri/icons"
volume_icon="$icons/m1-music-installer.icns"
[ -d "$app" ] && [ ! -L "$app" ] && [ "$(basename "$app")" = "M1-Music.app" ] || {
    echo "Expected the M1-Music.app bundle" >&2; exit 1;
}
[ -f "$volume_icon" ] && [ ! -L "$volume_icon" ] || { echo "Missing M1 installer icon" >&2; exit 1; }
[ -d "$(dirname "$output")" ] && [ ! -e "$output" ] && [ ! -L "$output" ] || {
    echo "Output directory missing or existing output; refusing to overwrite" >&2; exit 1;
}
case "$output" in *.dmg) ;; *) echo "Output must end in .dmg" >&2; exit 1;; esac
/usr/bin/codesign --verify --deep --strict "$app"
python3 -I -B - "$app" "$icons/icon.icns" <<'CHECK_APP'
import hashlib, pathlib, plistlib, sys
app, expected = map(pathlib.Path, sys.argv[1:])
with (app / "Contents/Info.plist").open("rb") as f:
    info = plistlib.load(f)
assert info["CFBundleIdentifier"] == "com.braindumplabs.m1music", "Wrong app identity"
name = info["CFBundleIconFile"]
assert name and pathlib.Path(name).name == name
if not name.endswith(".icns"):
    name += ".icns"
icon = app / "Contents/Resources" / name
assert icon.is_file() and not icon.is_symlink()
sha = lambda p: hashlib.sha256(p.read_bytes()).digest()
assert sha(icon) == sha(expected), "App does not contain the current M1-Music icon"
CHECK_APP
staging="$(mktemp -d /tmp/m1-music-dmg.XXXXXX)"
mount="$staging/mount"
mkdir "$mount"
mounted=0
cleanup() {
    if [ "$mounted" = 1 ]; then
        if ! /usr/bin/hdiutil detach "$mount" -quiet; then
            printf 'Detach failed; retained owned staging: %s\n' "$staging" >&2
            return
        fi
    fi
    rm -rf -- "$staging"
}
trap cleanup EXIT
size_kib="$(du -sk "$app" | awk '{print $1}')"
size_mib=$(( 2 * ((size_kib + 1023) / 1024) + 128 ))
rw="$staging/editable.dmg"
/usr/bin/hdiutil create -size "$size_mib""m" -fs HFS+ -volname "M1-Music" "$rw" -quiet
/usr/bin/hdiutil attach -readwrite -nobrowse -noautoopen -mountpoint "$mount" "$rw" -quiet
mounted=1
/usr/bin/ditto "$app" "$mount/M1-Music.app"
ln -s /Applications "$mount/Applications"
cp "$volume_icon" "$mount/.VolumeIcon.icns"
/usr/bin/SetFile -a C "$mount"
/usr/bin/codesign --verify --deep --strict "$mount/M1-Music.app"
/usr/bin/hdiutil detach "$mount" -quiet
mounted=0
/usr/bin/hdiutil convert "$rw" -format UDZO -o "$staging/candidate.dmg" -quiet
/usr/bin/hdiutil verify "$staging/candidate.dmg"
/usr/bin/hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$mount" "$staging/candidate.dmg" -quiet
mounted=1
python3 -I -B - "$mount" "$app" "$volume_icon" "$icons/icon.icns" <<'CHECK_DMG'
import hashlib, os, pathlib, plistlib, subprocess, sys
mount, source, volume_icon, app_icon = map(pathlib.Path, sys.argv[1:])
sha = lambda p: hashlib.sha256(p.read_bytes()).digest()
info = plistlib.loads(subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", str(mount)]))
assert info["VolumeName"] == "M1-Music"
assert sorted(p.name for p in mount.iterdir() if not p.name.startswith(".")) == ["Applications", "M1-Music.app"]
assert (mount / "Applications").is_symlink() and os.readlink(mount / "Applications") == "/Applications"
assert sha(mount / ".VolumeIcon.icns") == sha(volume_icon)
assert "C" in subprocess.check_output(["/usr/bin/GetFileInfo", "-a", str(mount)], text=True)
bundle = mount / "M1-Music.app"
assert sha(bundle / "Contents/Info.plist") == sha(source / "Contents/Info.plist")
with (bundle / "Contents/Info.plist").open("rb") as f:
    plist = plistlib.load(f)
name = plist["CFBundleIconFile"]
assert name and pathlib.Path(name).name == name
if not name.endswith(".icns"):
    name += ".icns"
assert sha(bundle / "Contents/Resources" / name) == sha(app_icon)
subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
print("PASS M1-Music volume name, both icons, Finder flag, two entries and preserved app signature")
CHECK_DMG
/usr/bin/hdiutil detach "$mount" -quiet
mounted=0
# Store the same M1 installer artwork on the unopened DMG's Finder resource
# fork as well as the mounted volume. The image data itself must not change.
cp "$volume_icon" "$staging/installer.icns"
printf 'read '\''icns'\'' (-16455) "installer.icns";\n' > "$staging/installer-icon.r"
before="$(/usr/bin/shasum -a 256 "$staging/candidate.dmg" | awk '{print $1}')"
(cd "$staging" && /usr/bin/Rez -append installer-icon.r -o candidate.dmg)
/usr/bin/SetFile -a C "$staging/candidate.dmg"
[ "$before" = "$(/usr/bin/shasum -a 256 "$staging/candidate.dmg" | awk '{print $1}')" ]
/usr/bin/GetFileInfo -a "$staging/candidate.dmg" | grep -q C
[ ! -e "$output" ] && [ ! -L "$output" ] || exit 1
mv -n "$staging/candidate.dmg" "$output"
[ ! -e "$staging/candidate.dmg" ] && [ -f "$output" ]
printf 'Built local M1-Music DMG: %s\n' "$output"
printf 'DMG is not signed/notarized for distribution.\n'
