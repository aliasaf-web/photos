# Photos

A simple, local desktop photo viewer for Debian 13 (trixie) and the
[Tessera](https://github.com/aliasaf-web/tessera) desktop.

- Shows the pictures in `~/Pictures` (and sub-folders) as a thumbnail grid.
- You can add other folders, such as Downloads or an external drive, from the folder button at the top.
- Click a picture to see it large. Left and Right arrows move through the grid in display order, and Escape closes the viewer.
- Move pictures to the Trash: use the trash icon in the viewer, the Delete key, or right-click a thumbnail. You are asked to confirm first, and you can restore photos from the Trash folder.
- Opening a picture from the file manager (Open With → Photos) opens a viewer with its folder’s pictures. Opening several files lets you browse the selection.
- Keeps a local index in a SQLite database: `~/.local/share/photos/photos.db`.
- Thumbnails are cached in `~/.cache/photos/thumbs`.
- No internet access, no cloud, no accounts.

Built with Python, GTK 4 and libadwaita, like Tessera's own apps.

## Install on Debian 13

Download the latest `.deb` from the
[package folder](https://github.com/aliasaf-web/photos/tree/main/releases) and install it:

```sh
sudo apt install ./photos_0.1.10_all.deb
```

For an upgrade, close Photos first. Install over the existing version to keep your library and folder settings.

The package pulls in what it needs. Open **Photos** from the app menu.

To build the package yourself:

```sh
git clone https://github.com/aliasaf-web/photos.git ~/photos
cd ~/photos
sh packaging/build-deb.sh
sudo apt install ./dist/photos_*_all.deb
```

Or run it straight from the folder without installing:

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
~/photos/bin/photos
```

## Using it

- Put pictures in `~/Pictures`. The app scans it on start-up.
- The refresh button (top left) rescans after you add or remove pictures.
- The folder button (top left) lists the extra folders. Add one with **Add folder…**, or stop showing one with its trash icon. Removing a folder doesn't delete its files.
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
| `photos/library.py` | SQLite index: schema, migrations, folder scan, folder list, trash bookkeeping |
| `photos/app.py` | GTK 4 + libadwaita window, viewer and file-manager integration |
| `bin/photos` | Launcher for running from the folder |
| `data/org.local.Photos.desktop.in` | Desktop entry template |
| `install-desktop.sh` | Adds Photos to the app menu for your user (when running from the folder) |
| `packaging/build-deb.sh` | Builds the `.deb` package |
| `packaging/icons/` | App icon |
| `tests/test_library.py` | Tests for the index |
