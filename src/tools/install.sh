#!/bin/sh
# M1-Music local developer CLI installer. No remote download, environment setup or model download.
# For the normal product, use M1-Music.app and its bundled CLI.
set -eu

usage() {
    echo '       sh install.sh --archive FILE [--prefix DIR]   program only, from a local archive'
    echo '       sh install.sh --rollback [--prefix DIR]       restore the previous program'
    echo 'A local archive needs its .sha256 file beside it.'
    echo 'Default prefix: ~/Library/Application Support/M1-Music/bin.'
    echo 'No Python environment or models are installed by this script.'
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    else
        shasum -a 256 "$1" | awk '{print $1}'
    fi
}

install_m1() {
    prefix=${ACEMUSIC_INSTALL_DIR:-"$HOME/Library/Application Support/M1-Music/bin"}
    archive=
    rollback=false
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --archive|--prefix)
                [ "$#" -ge 2 ] || { echo "$1 needs a value; see sh install.sh --help" >&2; exit 2; }
                if [ "$1" = --archive ]; then archive=$2; else prefix=$2; fi
                shift 2 ;;
            --rollback) rollback=true; shift ;;
            --help|-h) usage; exit 0 ;;
            *) echo "Unknown argument: $1" >&2; exit 2 ;;
        esac
    done

    if [ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]; then
        echo 'M1-Music requires macOS ARM64.' >&2
        exit 1
    fi
    if [ "$rollback" = false ] && [ -z "$archive" ]; then
        echo 'Specify a local verified archive, or use the bundled CLI in M1-Music.app. No automatic download is supported.' >&2
        exit 2
    fi
    if [ "$rollback" = true ] && [ -n "$archive" ]; then
        echo 'Choose either --archive or --rollback.' >&2
        exit 2
    fi
    mkdir -p "$prefix"
    temporary=$(mktemp "$prefix/.acemusic.XXXXXX")
    cleanup() {
        rm -f "$temporary"
    }
    trap cleanup EXIT
    trap 'exit 130' HUP INT TERM
    destination=$prefix/acemusic
    previous=$prefix/acemusic.previous

    if [ "$rollback" = true ]; then
        [ -f "$previous" ] || { echo 'No previous installation to restore.' >&2; exit 1; }
        cp -p "$previous" "$temporary"
    else
        [ -f "$archive.sha256" ] || { echo "Missing checksum: $archive.sha256" >&2; exit 1; }
        expected=$(awk 'NR == 1 { print $1 }' "$archive.sha256")
        [ "$expected" = "$(sha256_of "$archive")" ] || { echo 'Archive checksum mismatch.' >&2; exit 1; }
        # Read only the named executable; archive paths never become filesystem destinations.
        tar -xOf "$archive" acemusic > "$temporary"
        chmod 755 "$temporary"
    fi
    "$temporary" --version
    replaced=false
    if [ -f "$destination" ]; then
        cp -p "$destination" "$previous"
        replaced=true
    fi
    mv -f "$temporary" "$destination"
    echo "Installed $destination"

    program=acemusic
    case ":$PATH:" in
        *":$prefix:"*) ;;
        *)
            program=$destination
            echo "To run it as \`acemusic\`, add this directory to PATH: $prefix" ;;
    esac
    if [ "$replaced" = true ]; then
        echo 'Existing settings and models were left unchanged.'
    fi
    echo 'This is a developer CLI only; the installable app provides its own runtime.'
}

install_m1 "$@"
