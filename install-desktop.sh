#!/bin/sh
# Adds Photos to your app menu for the current user.
# Run from the photos folder: sh install-desktop.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
bin="$here/bin/photos"
dest="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$dest"
icons="$(dirname "$dest")/icons/hicolor/512x512/apps"
mkdir -p "$icons"
install -m 644 "$here/packaging/icons/org.local.Photos.png" "$icons/"
python3 - "$here/data/org.local.Photos.desktop.in" "$bin" "$dest/org.local.Photos.desktop" <<'PYTHON'
from pathlib import Path
import sys

template, binary, output = sys.argv[1:]
binary = binary.replace('%', '%%')
quoted = ''.join(chr(92) + c if c in ('"', chr(92), '$', '`') else c for c in binary)
command = '"' + quoted.replace(chr(92), chr(92) * 2) + '"'
Path(output).write_text(Path(template).read_text().replace('@PHOTOS_BIN@', command))
PYTHON
chmod 644 "$dest/org.local.Photos.desktop"
echo "Installed: $dest/org.local.Photos.desktop"
echo "Launches: $bin"
