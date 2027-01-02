"""Run with python -m unittest test_gallery on a desktop with Tk available."""
import tempfile
import threading
import time
import tkinter as tk
import unittest
from collections import deque
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageFilter

from app import Gallery, Photo, analyze, suggest
from controls import Filmstrip, scan_settings
from folder_picker import choose_folder
from library import SortMenu
from overlay import Overlay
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

    def test_tab_names_stay_visible_after_clicks(self):
        self.samples()
        for state, target in self.library.tabs.items():
            target.event_generate("<Button-1>", x=45, y=20)
            self.window.update()
            self.assertEqual(self.app.view.get(), state)
            for name, tab in self.library.tabs.items():
                self.assertTrue(tab.winfo_viewable())
                self.assertEqual(tab.itemcget("name", "text").split(" (")[0], name.capitalize())
                self.assertIn(tab.find_withtag("name")[0], tab.find_above("icon"))
                x, y, right, bottom = tab.bbox("name")
                self.assertTrue(0 <= x < right <= tab.winfo_width())
                self.assertTrue(0 <= y < bottom <= tab.winfo_height())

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
        self.library.search_button.invoke()
        self.app.search.set("sUNset")
        self.window.update()
        self.assertEqual(len(self.app.visible), 1)
        self.assertTrue(self.library.clear.winfo_ismapped())
        self.library.clear.invoke()
        self.window.update()
        self.assertFalse(self.library.clear.winfo_ismapped())
        self.assertTrue(self.library.search_button.winfo_ismapped())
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

    def test_preview_comparison_and_selection(self):
        self.samples()
        a, b = self.app.photos[:2]
        b.subject = "animals"
        a.group = b.group = a.path
        dialog = show_preview(self.app, a)
        self.window.update()
        controls = [w for w in children(dialog) if isinstance(w, Button)]
        compare = next(w for w in controls if w.text == "Compare 2 shots")
        compare.invoke()
        self.window.update()
        labels = [w for w in children(dialog) if isinstance(w, tk.Label)]
        heading = next(w for w in labels if w["text"] == "Scan details")
        badge = next(w for w in labels if w["text"].strip() == "Scenery")
        self.assertGreater(badge.winfo_y(), heading.winfo_y())
        first_icon = badge["image"]
        self.assertTrue(first_icon)
        shots = [w for w in labels if w["text"].startswith(("Preferred  ·", "Alternative  ·"))]
        self.assertEqual(len(shots), 2)
        self.assertTrue(all(w.winfo_viewable() for w in shots))
        shots[1].event_generate("<Button-1>", x=40, y=12)
        self.wait_for(lambda: any("px" in w["text"] for w in labels))
        self.assertTrue(any(w["text"] == b.path.name for w in labels))
        self.assertEqual(badge["text"].strip(), "Animals")
        self.assertNotEqual(badge["image"], first_icon)
        next(w for w in controls if w.text == "Select photo").invoke()
        self.assertEqual(self.app.photo_state(b), "Selected")
        self.assertEqual(self.app.photo_state(a), "Needs Review")
        compare.invoke()
        self.window.update()
        self.assertFalse(shots[1].winfo_ismapped())
        dialog.dismiss()

    def test_category_menu_and_duplicate_order(self):
        self.samples()
        self.library.category_button.invoke()
        self.window.update()
        menu = self.window.grab_current()
        self.assertTrue(all(row["image"] for row in menu.rows))
        menu.rows[list(menu.OPTIONS).index("Animals")].event_generate("<Button-1>")
        self.window.update()
        self.assertEqual([p.path.stem for p in self.app.visible], ["Buddy"])
        self.assertEqual(self.app.filter_counts["Selected"], 1)
        first, best = self.app.photos[:2]
        first.group = best.group = best.path
        self.library.set_category("Duplicates")
        self.assertEqual(self.app.visible, [best, first])
        self.library.switch("Excluded")
        self.assertEqual(self.app.visible, [best])

    def test_duplicate_quality_and_safety(self):
        detector = SimpleNamespace(detect=lambda data: [])
        model = SimpleNamespace(assess=lambda image: ("animals", ""))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dog = samples()[3]
            dog.save(root / "best.png")
            dog.save(root / "copy.png")
            dog.filter(ImageFilter.GaussianBlur(2)).save(root / "blur.png")
            dog.save(root / "Screenshot.png")
            dog.resize((200, 400)).save(root / "portrait.png")
            photos = {p.stem: analyze(p, root, detector, model) for p in root.iterdir()}
            unsafe = analyze(root / "best.png", root, None, model)
            self.assertTrue(unsafe.needs_review)
            self.assertEqual(unsafe.category, "Animals")
            suggest(list(photos.values()), 10, threading.Event())
            self.assertEqual(photos["Screenshot"].category, "Screenshots")
            self.assertEqual(photos["portrait"].category, "Animals")
            self.assertTrue(photos["portrait"].suggested)
            self.assertTrue(photos["best"].suggested)
            for name in ("blur", "copy", "Screenshot"):
                self.assertEqual(photos[name].group, photos["best"].path)
                self.assertFalse(photos[name].suggested)

    def test_scan_filmstrip(self):
        previews = deque(maxlen=4)
        strip = Filmstrip(self.window, previews)
        self.assertFalse(strip.advance(0))
        self.assertFalse(strip.find_all())
        detector = SimpleNamespace(detect=lambda data: [])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "portrait.jpg"
            Image.new("RGB", (160, 240), "blue").save(path)
            for frame in range(6):
                analyze(path, root, detector, None, previews)
                self.assertEqual(previews[0][0], path.name)
                self.assertEqual(previews[0][1].size, (102, 74))
                strip.advance(frame)
                strip.advance(frame + .16)
                center = [222, 166, 110, 54, 54, 54][frame]
                if frame:
                    self.assertLess(strip.coords("highlight")[0], center)
                strip.advance(frame + .4)
                self.assertEqual(strip.coords("highlight"), [center, 41])
            self.assertEqual(len(strip.cards), 4)
            self.assertEqual([strip.coords(item)[0] for item, _ in strip.cards],
                             [54, 166, 278, 390])
            detector.detect = lambda data: [{"class": "BUTTOCKS_EXPOSED", "score": .9}]
            analyze(path, root, detector, None, previews)
            self.assertFalse(previews)

    def test_scan_reveals_strip_only_with_photos(self):
        def wait_for_cancel(cancel, events, *, previews):
            cancel.wait(5)
            return [], None

        self.app.start_job("scan", "Finding photos…", wait_for_cancel, self.app.cancel)
        try:
            panel = self.app.progress
            self.window.update()
            self.assertFalse(panel.strip.winfo_ismapped())
            self.assertEqual(panel.dialog.winfo_height(), 242)
            panel.update("Loading the local photo subject checker…")
            start = panel.last_arc[0]
            self.wait_for(lambda: panel.last_arc[0] != start)
            panel.update("Scanning 1 of 3 — beach.jpg")
            self.wait_for(lambda: panel.last_arc[1] != 100)
            self.assertGreater(panel.last_arc[1], 0)
            start = panel.last_arc[0]
            self.wait_for(lambda: panel.last_arc[0] != start)
            self.app.previews.append(("beach.jpg", Image.new("RGB", (102, 74), "blue")))
            self.wait_for(lambda: panel.strip.winfo_ismapped())
            panel.update("Scanning 2 of 3 — mountain.jpg")
            self.assertEqual(panel.detail["text"], "beach.jpg")
            self.assertGreater(panel.detail.winfo_y(), panel.strip.winfo_y() + 82)
            panel.update("Comparing similar photos…")
            self.assertEqual(panel.detail["text"], "Comparing similar photos…")
            self.assertEqual(panel.dialog.winfo_height(), 344)
            self.assertTrue(panel.button.winfo_ismapped())
        finally:
            self.app.cancel_scan()
            self.wait_for(lambda: self.app.job is None)

    def test_scan_cancel_and_export(self):
        self.samples()
        original = set(self.app.selected)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.app.start_scan(folder)
            self.app.cancel_scan()
            self.wait_for(lambda: self.app.job is None)
            self.assertEqual(original, self.app.selected)
            with patch("app.choose_folder", side_effect=lambda w, t, callback, **kw: callback(folder)):
                self.app.start_export()
                dialog = self.window.grab_current()
                self.assertIsInstance(dialog, Overlay)
                self.assertEqual(list(folder.iterdir()), [])
                next(w for w in children(dialog) if isinstance(w, Button) and w.text == "Copy photos").invoke()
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

    def test_in_window_navigation(self):
        chosen = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "Album").mkdir()
            dialog = choose_folder(self.window, "Choose a folder", chosen.append, initial=path)
            browser = dialog.winfo_children()[0]
            self.wait_for(lambda: browser.folders.get_children())
            self.assertIs(self.window.grab_current(), dialog)
            self.assertIs(dialog.winfo_toplevel(), self.window)
            browser.folders.selection_set(browser.folders.get_children()[0])
            browser.confirm()
            self.wait_for(lambda: chosen)
            self.assertEqual(chosen, [path / "Album"])
            self.assertIsNone(self.window.grab_current())
        self.samples()
        self.assertTrue(self.library.search_area.winfo_ismapped())
        self.assertIs(self.library.search_area.master, self.app.header)
        self.assertFalse(self.library.field.winfo_ismapped())
        self.assertTrue(self.library.search_button.winfo_ismapped())
        self.app.focus_search()
        self.window.update()
        self.assertTrue(self.library.field.winfo_ismapped())
        self.assertGreater(self.library.field.winfo_width(), 90)
        self.library.clear_search()
        dialog = show_preview(self.app, self.app.photos[0])
        self.window.update()
        self.assertIs(dialog.winfo_toplevel(), self.window)
        self.assertTrue(dialog.backdrop.winfo_ismapped())
        self.assertFalse(any(isinstance(w, tk.Toplevel) for w in children(self.window)))
        self.window.geometry("1060x710")
        self.window.update()
        self.assertEqual(dialog.winfo_width(), self.window.winfo_width()-80)
        dialog.dismiss()
        self.assertIsNone(self.window.grab_current())
        self.assertFalse(dialog.backdrop.winfo_exists())

    def test_folder_trail_and_date_menu(self):
        self.samples()
        source = Path("Pictures") / "iPhone Backups" / "Family gathering"
        photos = self.app.photos[:4]
        for photo, day in zip(photos, (2, None, 2, 1)):
            photo.date = datetime(2026, 12, day) if day else None
        self.app.show_results(photos, source, None)
        self.window.update()
        self.assertEqual(self.library.parent_crumb["text"], "iPhone Backups")
        self.assertEqual(self.library.current_crumb["text"], "Family gathering")
        self.assertTrue(self.library.separator.winfo_ismapped())
        with patch.object(self.app, "choose") as choose:
            self.library.parent_crumb.event_generate("<Button-1>")
            choose.assert_called_once_with(source.parent)
        original = self.app.photos.copy()
        selected = self.app.selected.copy()
        for order, expected in (("oldest", [3, 0, 2, 1]), ("newest", [0, 2, 3, 1]),
                                ("scan", [0, 1, 2, 3])):
            self.library.sort_button.invoke()
            self.window.update()
            menu = self.window.grab_current()
            self.assertIsInstance(menu, SortMenu)
            self.assertIs(menu.winfo_toplevel(), self.window)
            menu.rows[list(menu.OPTIONS).index(order)].event_generate("<Button-1>")
            self.window.update()
            self.assertIsNone(self.window.grab_current())
            self.assertEqual(self.app.visible, [original[i] for i in expected])
            self.assertEqual(self.app.photos, original)
            self.assertEqual(self.app.selected, selected)
        self.library.set_sort("oldest")
        self.library.switch("Excluded")
        self.assertEqual(self.app.visible, [original[2], original[1]])
        self.app.search.set("Lake")
        self.assertEqual(self.app.visible, [original[1]])
        self.library.clear_search()
        self.assertEqual(self.app.visible, [original[2], original[1]])

    def test_modal_keyboard_and_rescan(self):
        self.samples()
        self.app.show_criteria()
        self.window.update()
        guide = self.window.grab_current()
        self.assertIsInstance(guide, Overlay)
        self.assertIs(guide.winfo_toplevel(), self.window)
        close = next(w for w in children(guide) if isinstance(w, Button))
        self.assertIn(str(guide), close.bindtags())
        self.assertNotIn(str(self.window), close.bindtags())
        self.assertTrue(guide.bind("<Escape>"))
        if self.window.focus_get() is None:
            # Tk drops synthetic key events in background windows. Dispatch
            # the same binding as a virtual event without stealing focus.
            guide.tk.call("bind", str(guide), "<<TestDismiss>>", guide.bind("<Escape>"))
            close.event_generate("<<TestDismiss>>")
        else:
            close.event_generate("<Escape>")
        self.window.update()
        self.assertIsNone(self.window.grab_current())

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.app.show_results(self.app.photos, folder, None)
            self.app.toggle(self.app.photos[0])
            original = set(self.app.selected)
            self.library.rescan.invoke()
            self.window.update()
            settings = self.window.grab_current()
            rescan = next(w for w in children(settings) if isinstance(w, Button) and w.text == "Rescan folder")
            field = next(w for w in children(settings) if isinstance(w, tk.Entry))
            field.delete(0, "end")
            field.insert(0, "0")
            rescan.invoke()
            self.assertIs(self.window.grab_current(), settings)
            field.delete(0, "end")
            field.insert(0, "10")
            rescan.invoke()
            self.window.update()
            confirm = self.window.grab_current()
            self.assertIsInstance(confirm, Overlay)
            self.assertFalse(settings.winfo_exists())
            self.assertIsNone(self.app.job)
            confirm.dismiss()
            self.assertEqual(self.app.selected, original)
            self.assertIsNone(self.window.grab_current())

    def test_invalid_folder_and_cancel(self):
        with tempfile.TemporaryDirectory() as directory:
            panel = choose_folder(self.window, "Choose a folder", self.fail, initial=Path(directory))
            browser = panel.winfo_children()[0]
            browser.path.set(str(Path(directory) / "missing"))
            browser.confirm()
            self.wait_for(lambda: browser.timer is None)
            self.assertTrue(browser.message.winfo_ismapped())
            self.assertTrue(browser.entry["state"] == "normal")
            self.assertIs(self.window.grab_current(), panel)
            panel.dismiss()
            self.assertIsNone(self.window.grab_current())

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
