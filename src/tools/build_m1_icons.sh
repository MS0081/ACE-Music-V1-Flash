#!/bin/bash
# Reproduce or verify the derivative icons from the committed 1024px masters.
set -euo pipefail
mode=""
if [ "$#" = 1 ]; then mode="$1"; fi
[ "$#" = 1 ] && { [ "$mode" = "--check" ] || [ "$mode" = "--write" ]; } || {
    echo "Usage: build_m1_icons.sh --check|--write" >&2; exit 2;
}
root="$(cd "$(dirname "$0")/../.." && pwd)"
icons="$root/src/desktop/src-tauri/icons"
work="$(mktemp -d /tmp/m1-music-icons.XXXXXX)"
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/app.iconset" "$work/dmg.iconset" "$work/ico"
for kind in app dmg; do
    if [ "$kind" = app ]; then
        source="$icons/m1-music-app.png"
    else
        source="$icons/m1-music-installer.png"
    fi
    for n in 16 32 128 256 512; do
        /usr/bin/sips -z "$n" "$n" "$source" --out "$work/$kind.iconset/icon_""$n""x""$n"".png" >/dev/null
        n2=$((n*2))
        /usr/bin/sips -z "$n2" "$n2" "$source" --out "$work/$kind.iconset/icon_""$n""x""$n""@2x.png" >/dev/null
    done
    /usr/bin/iconutil -c icns "$work/$kind.iconset" -o "$work/$kind.icns"
done
for n in 16 32 48 64 128 256; do
    /usr/bin/sips -z "$n" "$n" "$icons/m1-music-app.png" --out "$work/ico/$n.png" >/dev/null
done
# Standard ICO wrapper around the native PNG derivatives; no image dependency.
python3 -I -B - "$work" <<'PACK_ICO'
import pathlib, struct, sys
w=pathlib.Path(sys.argv[1])
sizes=(16,32,48,64,128,256)
blobs=[(w/"ico"/f"{n}.png").read_bytes() for n in sizes]
offset=6+16*len(sizes)
entries=[]
for n, data in zip(sizes, blobs):
    entries.append(struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(data),offset))
    offset += len(data)
(w/"app.ico").write_bytes(struct.pack("<HHH",0,1,len(sizes))+b"".join(entries)+b"".join(blobs))
PACK_ICO
for mapping in "app.iconset/icon_512x512.png:icon.png" "app.icns:icon.icns" "app.ico:icon.ico" "dmg.icns:m1-music-installer.icns"; do
    srcname="$(echo "$mapping" | cut -d: -f1)"
    destname="$(echo "$mapping" | cut -d: -f2)"
    if [ "$mode" = "--check" ]; then
        cmp "$work/$srcname" "$icons/$destname"
        printf 'Verified %s\n' "$destname"
    else
        cp "$work/$srcname" "$icons/$destname"
    fi
done
