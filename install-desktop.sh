#!/bin/sh
# Adds Photos to your app menu for the current user.
# Run from the photos folder: sh install-desktop.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
bin="$here/bin/photos"
dest="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$dest"
sed "s|@PHOTOS_BIN@|$bin|" "$here/data/org.local.Photos.desktop.in" > "$dest/org.local.Photos.desktop"
chmod 644 "$dest/org.local.Photos.desktop"
echo "Installed: $dest/org.local.Photos.desktop"
echo "Launches: $bin"
