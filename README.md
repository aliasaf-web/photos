# Photos

A simple, local desktop photo viewer for Debian 13 (trixie) and the
[Tessera](https://github.com/aliasaf-web/tessera) desktop.

- Shows every picture in `~/Pictures` (including sub-folders) as a thumbnail grid.
- Click a picture to see it large. Left/Right arrows move between photos, Escape closes.
- Keeps a local index in a SQLite database: `~/.local/share/photos/photos.db`.
- Thumbnails are cached in `~/.cache/photos/thumbs`.
- No internet access, no cloud, no accounts.

Built with Python, GTK 4 and libadwaita, like Tessera's own apps.

## Install on Debian 13

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
git clone https://github.com/aliasaf-web/photos.git ~/photos
cd ~/photos
git checkout arena/149f433c-photos
```

The app lives on the `arena/149f433c-photos` branch. A plain clone gives the
default branch, which does not have it yet, so the `git checkout` step is needed.

Run it:

```sh
~/photos/bin/photos
```

Optional app-menu entry (works from wherever you cloned the folder):

```sh
sh ~/photos/install-desktop.sh
```

## Using it

- Put pictures in `~/Pictures`. The app scans it on start-up.
- Press the refresh button (top left) after adding or removing photos.
- Supported formats: JPEG, PNG, GIF, BMP, WebP, TIFF (whatever GdkPixbuf can read).
  iPhone HEIC files are not supported yet.

## Tests

The database and scanning code has no GUI dependency:

```sh
python3 -m unittest discover -s tests -t .
```

## Layout

| Path | What it is |
| --- | --- |
| `photos/library.py` | SQLite index: schema, migrations, folder scan |
| `photos/app.py` | GTK 4 + libadwaita window and photo viewer |
| `bin/photos` | Launcher |
| `data/org.local.Photos.desktop.in` | Desktop entry template |
| `install-desktop.sh` | Adds Photos to the app menu for your user |
| `tests/test_library.py` | Tests for the index |
