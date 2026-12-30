"""Run with python -m unittest test_gallery on a desktop with Tk available."""
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import Gallery, Photo
from controls import scan_settings
from people import Group, review_people
from preview import show_preview
from theme import Button
from welcome import samples


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


class GalleryTests(unittest.TestCase):
    def setUp(self):
        self.window = tk.Tk()
        self.errors = []
        self.window.report_callback_exception = lambda _, exc, tb: self.errors.append(exc)
        self.app = Gallery(self.window)
        self.library = self.app.library
        self.grid = self.library.grid_view
        self.window.geometry("820x540")
        self.window.update()

    def tearDown(self):
        self.app.close()
        if self.errors:
            raise self.errors[0]

    def wait_for(self, condition, timeout=5):
        deadline = time.monotonic() + timeout
        while not condition():
            self.window.update()
            if self.errors:
                raise self.errors[0]
            self.assertLess(time.monotonic(), deadline, "UI timed out")
            time.sleep(.01)
        self.window.update()

    def samples(self):
        self.app.show_samples()
        self.wait_for(lambda: self.grid.images and not self.grid.pending)

    def test_setup_and_resizing(self):
        welcome = self.app.welcome
        self.wait_for(lambda: hasattr(welcome, "image"))
        self.assertLessEqual(welcome.copy.winfo_x() + welcome.copy.winfo_width(), welcome.art.winfo_x())
        self.assertLessEqual(welcome.copy.winfo_height(), welcome.winfo_height())
        for source in (None, Path("Example/Photos")):
            scan_settings(self.app, source)
            self.window.update()
            dialog = self.window.grab_current()
            buttons = [w for w in children(dialog) if isinstance(w, Button)]
            for button in buttons:
                self.assertTrue(button.winfo_ismapped(), button.text)
                self.assertEqual(button.winfo_reqheight(), button.winfo_height(), button.text)
            next(b for b in buttons if b.text == "On").invoke()
            next(b for b in buttons if b.icon == "plus").invoke()
            if source:
                dialog.destroy()
            else:
                next(b for b in buttons if b.text == "Save settings").invoke()
                self.assertFalse(self.app.recursive.get())
                self.assertEqual(self.app.limit.get(), "51")
                self.app.recursive.set(True)
        self.samples()
        self.window.geometry("1240x760")
        self.wait_for(lambda: len(self.grid.rows) == 5)
        self.library.change_size()
        self.assertGreater(len(self.grid.rows), 5)
        self.library.exit_demo.invoke()
        self.window.update()
        self.assertTrue(welcome.winfo_ismapped())
        self.assertFalse(self.app.selected)
        self.assertFalse(self.app.visible)

    def test_filters_selection_and_undo(self):
        self.samples()
        self.library.switch("Needs Review")
        initial = self.app.visible.copy()
        self.assertEqual(len(initial), 3)
        x, y, w, h = self.grid.tiles[0]
        self.grid.click(SimpleNamespace(x=x+w-62, y=y+25))
        self.assertEqual(self.app.photo_state(initial[0]), "Excluded")
        self.grid.click(SimpleNamespace(x=x+w-25, y=y+25))
        self.assertEqual(self.app.photo_state(initial[1]), "Selected")
        self.assertEqual(len(self.app.visible), 1)
        self.app.undo()
        self.app.undo()
        self.assertEqual(self.app.visible, initial)
        self.library.switch("All Photos")
        self.app.search.set("sUNset")
        self.window.update()
        self.assertEqual(len(self.app.visible), 1)
        self.assertTrue(self.library.clear.winfo_ismapped())
        self.library.clear.invoke()
        self.window.update()
        self.assertFalse(self.library.clear.winfo_ismapped())
        self.assertEqual(len(self.app.visible), 9)
        self.grid.key(SimpleNamespace(keysym="Right"))
        active = self.app.visible[self.grid.active]
        self.grid.key(SimpleNamespace(keysym="space"))
        self.assertEqual(self.app.photo_state(active), "Selected")
        self.app.undo()
        self.assertEqual(self.app.photo_state(active), "Excluded")

    def test_review_people_and_preview(self):
        self.samples()
        original = set(self.app.selected)
        images = {path: samples()[0] for path in original}
        review_people(self.window, [Group(samples()[0], original)], images, 0, self.app.exclude_people)
        self.window.update()
        dialog = self.window.grab_current()
        grid = next(w for w in children(dialog) if isinstance(w, tk.Canvas) and not isinstance(w, Button))
        grid.toggle()
        buttons = [w for w in children(dialog) if isinstance(w, Button)]
        next(b for b in buttons if b.text.startswith("Review matches")).invoke()
        grid.toggle()  # Keep one matched photo.
        next(b for b in buttons if b.text.startswith("Remove")).invoke()
        self.assertEqual(len(self.app.selected), 1)
        self.app.undo()
        self.assertEqual(original, self.app.selected)
        dialog = show_preview(self.app, self.app.visible[0])
        self.window.update()
        buttons = [w for w in children(dialog) if isinstance(w, Button)]
        next(b for b in buttons if b.icon == "arrow").invoke()
        next(b for b in buttons if b.icon == "minus").invoke()
        self.assertEqual(len(self.app.visible), 2)
        next(b for b in buttons if b.icon == "close").invoke()
        self.app.undo()
        self.assertEqual(original, self.app.selected)

    def test_scan_cancel_and_export(self):
        self.samples()
        original = set(self.app.selected)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.app.start_scan(folder)
            self.app.cancel_scan()
            self.wait_for(lambda: self.app.job is None)
            self.assertEqual(original, self.app.selected)
            with patch("app.filedialog.askdirectory", return_value=directory), \
                    patch("app.messagebox.askyesno", return_value=True):
                self.app.start_export()
                self.wait_for(lambda: self.app.job is None)
            for path in original:
                self.assertEqual(path.read_bytes(), (self.app.output / path.name).read_bytes())
            self.app.status.set("")
            self.window.update()
            self.assertTrue(self.library.open.winfo_ismapped())
            self.assertEqual(self.library.open.winfo_width(), self.library.open.winfo_reqwidth())
            self.app.recursive.set(False)
            self.app.start_scan(folder)
            self.wait_for(lambda: self.app.job is None)
            self.assertFalse(self.app.demo)
            self.assertEqual(self.app.photos, [])
            self.assertTrue(self.library.rescan.winfo_ismapped())

    def test_large_collection_and_unreadable_files(self):
        photos = [Photo(Path(f"{n}.jpg"), aspect=.7+(n%8)/5, readable=False) for n in range(10000)]
        self.app.show_results(photos, Path("Pictures"), None)
        self.wait_for(lambda: self.grid.tiles)
        self.grid.key(SimpleNamespace(keysym="End"))
        self.window.update()
        self.assertIn(9999, self.grid.indices)
        self.assertLess(len(self.grid.indices), 50)
        self.grid.key(SimpleNamespace(keysym="space"))
        self.assertFalse(self.app.selected)
        self.app.search.set("no matches")
        self.assertFalse(self.grid.tiles)
        self.assertFalse(self.app.visible)
