#!/bin/sh
# Builds dist/photos_<version>_all.deb. Install it with:
#   sudo apt install ./dist/photos_0.1.0_all.deb
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
version=$(python3 -c "import sys; sys.path.insert(0, '$here'); from photos import __version__; print(__version__)")
stage="$here/build/deb/photos_${version}_all"
rm -rf "$stage"
mkdir -p "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/share/photos" \
         "$stage/usr/share/applications" "$stage/usr/share/doc/photos"

cp -r "$here/photos" "$stage/usr/share/photos/"
find "$stage/usr/share/photos" -name __pycache__ -prune -exec rm -rf {} +

cat > "$stage/usr/bin/photos" <<'PY'
#!/usr/bin/python3
import sys

sys.path.insert(0, "/usr/share/photos")
from photos.app import run  # noqa: E402

sys.exit(run())
PY
chmod 755 "$stage/usr/bin/photos"

sed "s|@PHOTOS_BIN@|/usr/bin/photos|" "$here/data/org.local.Photos.desktop.in" \
  > "$stage/usr/share/applications/org.local.Photos.desktop"
chmod 644 "$stage/usr/share/applications/org.local.Photos.desktop"

cat > "$stage/DEBIAN/postinst" <<'SH'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
fi
exit 0
SH
chmod 755 "$stage/DEBIAN/postinst"
cp "$here/README.md" "$stage/usr/share/doc/photos/README.md"

mkdir -p "$stage/usr/share/icons/hicolor/512x512/apps"
cp "$here/packaging/icons/org.local.Photos.png" "$stage/usr/share/icons/hicolor/512x512/apps/org.local.Photos.png"
chmod 644 "$stage/usr/share/icons/hicolor/512x512/apps/org.local.Photos.png"

cat > "$stage/DEBIAN/control" <<CTL
Package: photos
Version: ${version}
Section: graphics
Priority: optional
Architecture: all
Depends: python3 (>= 3.11), python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-adw-1 (>= 1.5)
Maintainer: Local build <photos@localhost>
Description: Simple local photo viewer
 Shows the pictures in your Pictures folder as a thumbnail grid and lets
 you view each one large. Keeps a local SQLite index. No cloud, no internet.
CTL

mkdir -p "$here/dist"
dpkg-deb --root-owner-group --build "$stage" "$here/dist/photos_${version}_all.deb" >/dev/null
echo "Built: $here/dist/photos_${version}_all.deb"
