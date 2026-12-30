"""GTK 4 + libadwaita desktop window for the photo library."""

from __future__ import annotations

import os
import sys
import sqlite3
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from photos import __version__, library  # noqa: E402
from photos.thumbs import cached_thumb, prune_thumbnails, metadata_key  # noqa: E402
from photos.images import load_image, make_thumbnail
from photos.jobs import ImageJobs  # noqa: E402

APP_ID = "org.local.Photos"


def display_image(picture, image):
    picture.set_paintable(Gdk.Texture.new_for_pixbuf(image) if image is not None else None)


def confirm_trash(parent: Gtk.Widget, name: str, on_yes) -> None:
    """Ask before moving a photo to the Trash. ``on_yes`` runs only on confirmation."""
    dlg = Adw.AlertDialog(
        heading=f"Move “{name}” to Trash?",
        body="You can restore it from the Trash folder.",
    )
    dlg.add_response("cancel", "Cancel")
    dlg.add_response("trash", "Move to Trash")
    dlg.set_response_appearance("trash", Adw.ResponseAppearance.DESTRUCTIVE)
    dlg.set_default_response("cancel")
    dlg.set_close_response("cancel")

    def on_response(_dialog, response):
        if response == "trash":
            on_yes()

    dlg.connect("response", on_response)
    dlg.present(parent)


class ViewerWindow(Adw.Window):
    """Shows one photo large. Left/Right move, Escape closes."""

    def __init__(self, app: Adw.Application, paths: list[str], index: int):
        super().__init__(application=app, default_width=1000, default_height=720)
        parent = app.props.active_window
        if isinstance(parent, MainWindow):
            self.set_transient_for(parent)
        self.paths = list(paths)
        self.loads = ImageJobs(lambda path: load_image(path, 4096), GLib.idle_add, 1)
        self.connect("close-request", self._closing)
        self.index = index

        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, hexpand=True, vexpand=True)
        self.title_widget = Adw.WindowTitle(title="", subtitle="")

        header = Adw.HeaderBar()
        header.set_title_widget(self.title_widget)
        trash = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Move to Trash")
        trash.add_css_class("flat")
        trash.connect("clicked", lambda *_: self._confirm_trash())
        header.pack_end(trash)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.picture)
        self.set_content(view)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        self._show()
        self.maximize()

    def _show(self):
        path = self.paths[self.index]
        self.picture.set_paintable(None)
        self.loads.request(path, self.picture, self._loaded)
        name = Path(path).name
        self.title_widget.set_title(name)
        self.title_widget.set_subtitle(f"{self.index + 1} of {len(self.paths)}")
        self.set_title(name)

    def _closing(self, *_):
        self.loads.close()
        return False

    def _loaded(self, picture, image):
        display_image(picture, image)
        if image is None:
            self.title_widget.set_subtitle("Could not load this image")

    def _confirm_trash(self):
        path = self.paths[self.index]
        confirm_trash(self, Path(path).name, lambda: self._trashed(path))

    def _trashed(self, path):
        if path in self.paths:
            self.get_application().trash_photo(path, self)

    def discard_photo(self, path):
        if path not in self.paths:
            return
        removed = self.paths.index(path)
        self.paths.pop(removed)
        if removed < self.index:
            self.index -= 1
        if not self.paths:
            self.close()
            return
        self.index = min(self.index, len(self.paths) - 1)
        self._show()

    def _on_key(self, _ctrl, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval == Gdk.KEY_Delete:
            self._confirm_trash()
            return True
        if keyval == Gdk.KEY_Right and self.index < len(self.paths) - 1:
            self.index += 1
            self._show()
            return True
        if keyval == Gdk.KEY_Left and self.index > 0:
            self.index -= 1
            self._show()
            return True
        return False


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title="Photos", default_width=1100, default_height=760)
        self.pictures_dir = library.default_pictures_dir()
        self.db = library.open_db(library.default_db_path())  # main-thread connection (reads)
        self.paths: list[str] = []
        self.scanning = False
        self.scan_again = False
        self.closed = False
        self.connect("close-request", self._closing)

        self.store = Gio.ListStore(item_type=Gtk.StringObject)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_setup)
        factory.connect("bind", self._on_bind)
        self.grid = Gtk.GridView(model=Gtk.NoSelection(model=self.store), factory=factory,
                                 max_columns=20, min_columns=2, single_click_activate=True)
        self.grid.connect("activate", self._on_activate)

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(self.grid)

        self.empty = Adw.StatusPage(icon_name="image-x-generic-symbolic",
                                    title="No photos yet",
                                    description=f"Put pictures in {self.pictures_dir} and press Refresh.")

        self.stack = Gtk.Stack()
        self.stack.add_named(scroller, "grid")
        self.stack.add_named(self.empty, "empty")

        self.thumbnails = ImageJobs(make_thumbnail, GLib.idle_add)
        factory.connect("unbind", lambda _, item: self.thumbnails.cancel(item.get_child()))

        self.spinner = Gtk.Spinner()
        self.refresh_button = Gtk.Button(icon_name="view-refresh-symbolic",
                                         tooltip_text="Scan Pictures folder again")
        self.refresh_button.connect("clicked", lambda *_: self.rescan())
        self.folders_button = Gtk.Button(icon_name="folder-symbolic",
                                         tooltip_text="Choose which folders to show")
        self.folders_button.connect("clicked", lambda *_: self.show_folders())

        header = Adw.HeaderBar()
        header.pack_start(self.refresh_button)
        header.pack_start(self.folders_button)
        header.pack_end(self.spinner)
        self.window_title = Adw.WindowTitle(title="Photos", subtitle="")
        header.set_title_widget(self.window_title)

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(self.stack)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.toasts)
        self.set_content(view)

        self.rescan()

    # --- grid cells -------------------------------------------------------
    def _on_setup(self, _factory, item):
        pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER)
        pic.set_size_request(160, 160)
        pic.add_css_class("card")

        # Right-click menu, hidden until used.
        menu = Gtk.Popover()
        menu.set_parent(pic)
        trash_btn = Gtk.Button(label="Move to Trash")
        trash_btn.add_css_class("flat")
        menu.set_child(trash_btn)

        def ask(*_):
            menu.popdown()
            self._confirm_trash_path(pic._path)

        trash_btn.connect("clicked", ask)
        pic._menu = menu
        pic._path = ""

        click = Gtk.GestureClick(button=3)
        click.connect("pressed", lambda *_: pic._menu.popup())
        pic.add_controller(click)
        item.set_child(pic)

    def _on_bind(self, _factory, item):
        path = item.get_item().get_string()
        pic = item.get_child()
        pic._path = path
        pic.set_tooltip_text(Path(path).name)
        pic.set_paintable(None)
        if not self.closed:
            self.thumbnails.request(path, pic, display_image)

    def _closing(self, *_):
        self.closed = True
        self.thumbnails.close()
        self.db.close()
        return False

    def _confirm_trash_path(self, path):
        confirm_trash(self, Path(path).name, lambda: self.get_application().trash_photo(path, self))

    def _on_activate(self, _grid, position):
        if 0 <= position < len(self.paths):
            ViewerWindow(self.get_application(), self.paths, position).present()

    # --- data -------------------------------------------------------------
    def _reload(self, paths):
        self.paths = paths
        self.store.splice(0, self.store.get_n_items(), [Gtk.StringObject.new(p) for p in paths])
        self._update_count()

    def discard_photo(self, path):
        if path in self.paths:
            position = self.paths.index(path)
            self.paths.pop(position)
            self.store.remove(position)
            self._update_count()
        if self.scanning:
            self.scan_again = True

    def _update_count(self):
        n = len(self.paths)
        self.window_title.set_subtitle(f"{n} photo{'s' if n != 1 else ''}")
        self.stack.set_visible_child_name("grid" if n else "empty")

    def rescan(self):
        if self.scanning:
            self.scan_again = True
            return
        self.scanning = True
        self.spinner.start()
        self.refresh_button.set_sensitive(False)

        def work():
            paths, message = None, None
            try:
                conn = library.open_db(library.default_db_path())
                try:
                    paths, found, offline, errors = library.sync_configured(conn)
                finally:
                    conn.close()
                if errors:
                    message = "Some photos could not be read."
                elif offline:
                    message = f"Folder unavailable: {offline[0]}"
                if not offline and not errors:
                    try:
                        prune_thumbnails({metadata_key(p, *info) for p, info in found.items()})
                    except OSError:
                        pass
            except Exception as exc:
                print(f"photos: scan failed: {exc}", file=sys.stderr)
                message = "Scan failed. Check the folders and try Refresh."
            GLib.idle_add(self._scan_done, paths, message)

        threading.Thread(target=work, daemon=True).start()

    # --- folder choice ----------------------------------------------------
    def show_folders(self, dialog_to_replace: Adw.PreferencesDialog | None = None):
        if dialog_to_replace is not None:
            dialog_to_replace.close()
        dlg = Adw.PreferencesDialog(title="Folders")
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Folders shown in Photos",
            description="Pictures is always included. Folders inside Pictures are already shown.",
        )
        add = Gtk.Button(label="Add folder…", valign=Gtk.Align.CENTER)
        add.add_css_class("suggested-action")
        add.connect("clicked", lambda *_: self._choose_folder(dlg))
        group.set_header_suffix(add)

        group.add(Adw.ActionRow(title=str(self.pictures_dir), subtitle="Always included"))
        for path in library.list_folders(self.db):
            row = Adw.ActionRow(title=path)
            remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text="Stop showing this folder")
            remove.add_css_class("flat")
            remove.connect("clicked", lambda _b, p=path: self._remove_folder(dlg, p))
            row.add_suffix(remove)
            group.add(row)

        page.add(group)
        dlg.add(page)
        dlg.present(self)

    def _choose_folder(self, dlg):
        chooser = Gtk.FileDialog(title="Choose a folder with pictures")

        def done(_dialog, result):
            try:
                folder = chooser.select_folder_finish(result)
            except GLib.Error:
                return  # cancelled
            path = folder.get_path()
            try:
                added = path and library.add_folder(self.db, path)
            except (OSError, sqlite3.Error):
                self.toasts.add_toast(Adw.Toast(title="Could not add folder. Please retry."))
                return
            if added:
                self.rescan()
                self.show_folders(dlg)
            else:
                self.toasts.add_toast(Adw.Toast(
                    title="That folder is already shown, or it is inside Pictures."))

        chooser.select_folder(self, None, done)

    def _remove_folder(self, dlg, path):
        try:
            library.remove_folder(self.db, path)
        except (OSError, sqlite3.Error):
            self.toasts.add_toast(Adw.Toast(title="Could not remove folder. Please retry."))
            return
        self.rescan()
        self.show_folders(dlg)

    def _scan_done(self, paths, message):
        if self.closed:
            return False
        self.scanning = False
        if self.scan_again:
            self.scan_again = False
            self.rescan()
            return False
        self.spinner.stop()
        self.refresh_button.set_sensitive(True)
        if paths is not None:
            self._reload(paths)
        if message:
            self.toasts.add_toast(Adw.Toast(title=message))
        return GLib.SOURCE_REMOVE


class PhotosApplication(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.set_version(__version__)

    def _find_main_window(self) -> "MainWindow | None":
        for win in self.get_windows():
            if isinstance(win, MainWindow):
                return win
        return None

    def trash_photo(self, path: str, parent: Gtk.Widget) -> bool:
        """Move a photo to the Trash, drop it from the index, refresh the grid."""
        thumb = cached_thumb(path)
        try:
            Gio.File.new_for_path(path).trash(None)
        except GLib.Error as exc:
            err = Adw.AlertDialog(heading="Could not move photo to Trash", body=str(exc.message))
            err.add_response("ok", "OK")
            err.present(parent)
            return False
        if thumb is not None:
            try:
                thumb.unlink()
            except OSError:
                pass
        main = self._find_main_window()
        try:
            conn = library.open_db(library.default_db_path())
            try:
                library.forget_photo(conn, path)
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            print(f"photos: index cleanup failed: {exc}", file=sys.stderr)
            if main is not None:
                main.toasts.add_toast(Adw.Toast(title="Photo trashed. Refreshing the index."))
                main.rescan()
        for window in list(self.get_windows()):
            if isinstance(window, (MainWindow, ViewerWindow)):
                window.discard_photo(path)
        return True

    def do_activate(self):
        """Started from the app menu: show the library grid."""
        win = self._find_main_window()
        if win is None:
            win = MainWindow(self)
        win.present()

    def do_open(self, files, n_files, _hint):
        """Started from the file manager: show only the picture, not the grid."""
        paths = list(dict.fromkeys(f.get_path() for f in files if f.get_path()))
        if not paths:
            return
        first = paths[0]
        if len(paths) == 1:
            try:
                paths = library.images_in_folder(os.path.dirname(first))
            except OSError:
                paths = []
            if first not in paths:
                paths.append(first)
        ViewerWindow(self, paths, paths.index(first)).present()


def run(argv: list[str] | None = None) -> int:
    return PhotosApplication().run(argv if argv is not None else sys.argv)
