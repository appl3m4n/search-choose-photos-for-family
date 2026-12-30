from __future__ import annotations

import io
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import font
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageFilter, ImageOps, ImageStat, ImageTk

from family_relevance import load_relevance
from people import find_people, review_people


IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
CARD_COLORS = {
    "Selected": ("#137052", "#DCF5E9"),
    "Needs Review": ("#884900", "#FFF0CE"),
    "Excluded": ("#9D3644", "#FCE5E8"),
}
SCREENSHOT_NAME = re.compile(r"screenshot|screen[\s_-]*(?:shot|capture)", re.I)
SENSITIVE_LABELS = {
    "FEMALE_BREAST_EXPOSED",
    "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "BUTTOCKS_EXPOSED",
    "ANUS_EXPOSED",
}


@dataclass
class Photo:
    path: Path
    reason: str = ""
    quality: float = 0.0
    fingerprint: int = 0
    light: float = 0.0
    aspect: float = 1.0
    readable: bool = True
    suggested: bool = False
    subject: str = ""
    needs_review: bool = False


def image_paths(root: Path, recursive: bool, cancel: threading.Event):
    for directory, _, filenames in os.walk(root):
        if cancel.is_set():
            return
        for filename in filenames:
            if cancel.is_set():
                return
            path = Path(directory) / filename
            if path.suffix.lower() in IMAGE_TYPES and not path.is_symlink():
                yield path
        if not recursive:
            return


def analyze(path: Path, root: Path, detector, relevance) -> Photo:
    photo = Photo(path)
    try:
        with Image.open(path) as source:
            metadata = source.getexif()
            has_camera = bool(metadata.get(271) or metadata.get(272))
            width, height = source.size
            image = ImageOps.exif_transpose(source)
            image.thumbnail((960, 960), Image.Resampling.LANCZOS)
            image = image.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        photo.readable = False
        photo.reason = "Could not read this image."
        return photo

    gray = image.convert("L")
    photo.light = ImageStat.Stat(gray).mean[0]
    photo.aspect = image.width / image.height

    detail = gray.copy()
    detail.thumbnail((320, 320), Image.Resampling.LANCZOS)
    edges = detail.filter(ImageFilter.FIND_EDGES)
    if edges.width > 2 and edges.height > 2:
        edges = edges.crop((1, 1, edges.width - 1, edges.height - 1))
    sharpness = ImageStat.Stat(edges).stddev[0]
    photo.quality = min(sharpness, 55) - abs(photo.light - 128) * 0.24

    small = gray.resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(small.getdata())
    for y in range(8):
        for x in range(8):
            start = y * 9 + x
            photo.fingerprint <<= 1
            photo.fingerprint |= int(pixels[start] > pixels[start + 1])

    if SCREENSHOT_NAME.search(str(path.relative_to(root))):
        photo.reason = "Likely screenshot based on its file or folder name."
        return photo

    aspect = max(width, height) / min(width, height)
    if path.suffix.lower() == ".png" and not has_camera and aspect >= 1.65:
        photo.reason = "Possible screenshot based on its format and dimensions."
        return photo

    if detector is None:
        photo.needs_review = True
        photo.reason = "Needs manual review. The nudity check was unavailable."
        return photo

    # Encode the corrected, downscaled preview in memory for local inference.
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    try:
        detections = detector.detect(buffer.getvalue())
        for detection in detections:
            if detection["class"] in SENSITIVE_LABELS and detection["score"] >= 0.35:
                photo.reason = "Possible nudity. Review before sharing."
                photo.needs_review = True
                break
    except Exception:
        photo.reason = "Needs manual review. The nudity check failed for this file."
        photo.needs_review = True

    if not photo.reason:
        if relevance is None:
            photo.needs_review = True
            photo.reason = "Needs manual review. The subject checker was unavailable."
        else:
            try:
                photo.subject, photo.reason = relevance.assess(image)
                photo.needs_review = photo.reason.startswith("Needs review.")
            except Exception:
                photo.needs_review = True
                photo.reason = "Needs manual review. The subject check failed for this file."

    return photo


def suggest(photos: list[Photo], limit: int, cancel: threading.Event) -> None:
    candidates = sorted(
        (photo for photo in photos if not photo.reason),
        key=lambda photo: (-photo.quality, str(photo.path).casefold()),
    )
    if not candidates:
        return

    typical_quality = median(photo.quality for photo in candidates)
    # Index five bands. Hashes differing by at most four bits share a band.
    index: dict[tuple[int, int], list[int]] = {}
    representatives: list[Photo] = []

    for photo in candidates:
        if cancel.is_set():
            return

        bands = [
            (band, (photo.fingerprint >> (13 * band)) & 0x1FFF)
            for band in range(5)
        ]
        matches = {item for band in bands for item in index.get(band, ())}
        for item in sorted(matches):
            other = representatives[item]
            distance = (photo.fingerprint ^ other.fingerprint).bit_count()
            if (
                distance <= 4
                and abs(photo.light - other.light) <= 24
                and abs(photo.aspect - other.aspect) <= 0.10
            ):
                photo.reason = f"Similar to a higher-ranked photo: {other.path.name}"
                break
        if photo.reason:
            continue

        position = len(representatives)
        representatives.append(photo)
        for band in bands:
            index.setdefault(band, []).append(position)

        if position < limit:
            photo.suggested = True
            if photo.quality >= typical_quality:
                photo.reason = f"Suggested: {photo.subject}. Good sharpness and exposure."
            else:
                photo.reason = f"Suggested: {photo.subject}. Check image quality."
        else:
            photo.reason = "Outside the shortlist limit. You can still add it."


def scan(root, recursive, limit, cancel, events):
    files = sorted(image_paths(root, recursive, cancel))
    if cancel.is_set() or not files:
        return [], None

    events.put("Loading the local nudity checker…")
    detector = None
    warning = None
    try:
        from nudenet import NudeDetector

        detector = NudeDetector()
    except Exception:
        warning = "Nudity checker unavailable. Add photos manually after review."

    if cancel.is_set():
        return [], None

    events.put("Loading the local photo subject checker…")
    relevance = None
    try:
        relevance = load_relevance()
    except Exception:
        subject_warning = "Subject checker unavailable. Add photos manually after review."
        warning = f"{warning} {subject_warning}" if warning else subject_warning

    photos = []
    for number, path in enumerate(files, start=1):
        if cancel.is_set():
            return [], None
        events.put(f"Scanning {number:,} of {len(files):,} — {path.name}")
        photos.append(analyze(path, root, detector, relevance))

    events.put("Comparing similar photos and ranking the shortlist…")
    suggest(photos, limit, cancel)
    photos.sort(key=lambda photo: (not photo.suggested, -photo.quality, photo.path))
    return photos, warning


def export_photos(parent: Path, paths: list[Path], events):
    base = f"Family photos {datetime.now():%Y-%m-%d_%H-%M-%S}"
    suffix = 1
    while True:
        folder = parent / (base if suffix == 1 else f"{base} ({suffix})")
        try:
            folder.mkdir()
            break
        except FileExistsError:
            suffix += 1

    used = set()
    errors = []
    copied = 0
    for number, source in enumerate(paths, start=1):
        events.put(f"Copying {number:,} of {len(paths):,} — {source.name}")
        name = source.name
        suffix = 2
        while name.casefold() in used:
            name = f"{source.stem} ({suffix}){source.suffix}"
            suffix += 1
        used.add(name.casefold())
        target = folder / name
        try:
            shutil.copy2(source, target)
            copied += 1
        except OSError as error:
            errors.append(f"{source.name}: {error}")
            try:
                target.unlink(missing_ok=True)
            except OSError as cleanup_error:
                errors.append(f"Could not remove partial copy {name}: {cleanup_error}")

    return folder, copied, errors


@dataclass
class PhotoCard:
    item: int
    frame: tk.Frame
    photo: Photo
    preview: ttk.Button
    badge: tk.Label
    toggle: ttk.Button
    exclude: ttk.Button
    reason: ttk.Label


class Gallery:
    def __init__(self, window: tk.Tk):
        self.window = window
        self.source: Path | None = None
        self.output: Path | None = None
        self.photos: list[Photo] = []
        self.selected: set[Path] = set()
        self.review: set[Path] = set()
        self.history: list[tuple[set[Path], str]] = []
        self.visible = []
        self.cards: dict[int, PhotoCard] = {}
        self.thumbnail_worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.columns = 1
        self.row_height = 205 + 6 * font.nametofont("TkDefaultFont").metrics("linespace")

        self.executor = ThreadPoolExecutor(max_workers=1)
        self.events = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.job = None
        self.job_kind = ""
        self.closing = False

        self.source_text = tk.StringVar(value="Choose a photo folder to get started.")
        self.status = tk.StringVar(value="Ready")
        self.filters = {}
        self.view = tk.StringVar(value="All Photos")
        self.recursive = tk.BooleanVar(value=True)
        self.limit = tk.StringVar(value="50")

        window.title("Family Photo Picker")
        window.geometry("960x680")
        window.minsize(890, 640)
        window.protocol("WM_DELETE_WINDOW", self.close)

        shell = ttk.Frame(window, padding=16)
        shell.pack(fill="both", expand=True)
        header = ttk.Frame(shell)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Family Photo Picker", font=("TkDefaultFont", 20, "bold")).pack(side="left")
        ttk.Button(header, text="How photos are picked", command=self.show_criteria).pack(side="right")

        controls = ttk.Frame(shell)
        controls.pack(fill="x")
        self.choose_button = self.button(controls, "Choose Folder", self.choose)
        ttk.Checkbutton(controls, text="Include subfolders", variable=self.recursive).pack(
            side="left", padx=8
        )
        ttk.Label(controls, text="Max suggestions").pack(side="left")
        ttk.Spinbox(controls, from_=1, to=10000, width=6, textvariable=self.limit).pack(
            side="left", padx=6
        )
        self.scan_button = self.button(controls, "Scan Photos", self.start_scan)
        self.cancel_button = self.button(controls, "Cancel Scan", self.cancel_scan)
        ttk.Label(shell, textvariable=self.source_text).pack(anchor="w", pady=(8, 12))

        filters = ttk.Frame(shell)
        filters.pack(fill="x")
        ttk.Style(window).configure("Gallery.Toolbutton", padding=(12, 6))
        for label in ("All Photos", *CARD_COLORS):
            self.filters[label] = ttk.Radiobutton(
                filters, text=label, value=label, variable=self.view,
                command=self.reset_view, style="Gallery.Toolbutton",
            )
            self.filters[label].pack(side="left", padx=(0, 6))

        gallery = ttk.Frame(shell)
        gallery.pack(fill="both", expand=True, pady=10)
        self.canvas = tk.Canvas(gallery, highlightthickness=0, takefocus=True)
        self.scrollbar = ttk.Scrollbar(gallery, command=self.canvas.yview)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self.on_scroll)
        self.canvas.bind("<Configure>", self.layout)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            window.bind(event, self.wheel)
        self.canvas.bind("<Home>", lambda e: self.canvas.yview_moveto(0))
        self.canvas.bind("<End>", lambda e: self.canvas.yview_moveto(1))
        self.canvas.bind("<Prior>", lambda e: self.canvas.yview_scroll(-1, "pages"))
        self.canvas.bind("<Next>", lambda e: self.canvas.yview_scroll(1, "pages"))

        actions = ttk.Frame(shell)
        actions.pack(fill="x")
        self.undo_button = self.button(actions, "Undo", self.undo)
        self.people_button = self.button(actions, "Exclude People", self.start_people)
        self.copy_button = self.button(actions, "Copy Selected Photos", self.start_export)
        self.open_button = self.button(actions, "Open Output Folder", self.open_output)
        ttk.Label(shell, textvariable=self.status, wraplength=860).pack(
            anchor="w", pady=(10, 0)
        )

        self.render()
        window.after(100, self.poll)

    @staticmethod
    def button(parent, text, command):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side="left", padx=(0, 5))
        return button

    def show_criteria(self):
        dialog = tk.Toplevel(self.window)
        dialog.title("How photos are picked")
        dialog.transient(self.window)
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        close = ttk.Button(dialog, text="Close", command=dialog.destroy)
        close.pack(side="bottom", anchor="e", padx=16, pady=(0, 12))
        guide = ScrolledText(dialog, wrap="word", width=62, height=22, relief="flat",
                             font="TkDefaultFont", padx=16, pady=10)
        guide.pack(fill="both", expand=True, padx=12, pady=12)
        guide.tag_configure("heading", font="TkHeadingFont", spacing1=10, spacing3=3)
        sections = (
            ("What gets suggested?",
             "The app looks for people, gatherings, pets, outings and special occasions. "
             "It usually skips documents, products and everyday objects. If the subject "
             "check is unsure or unavailable, a visible face can qualify a photo."),
            ("What needs a closer look?",
             "The app leaves out likely screenshots, possible nudity and unreadable files. "
             "It also skips photos if the nudity check fails or the subject stays unclear. "
             "These checks can make mistakes. Review your selection before sharing."),
            ("Which shot wins?",
             "Sharper photos with balanced brightness rank higher. When two shots look "
             "nearly identical and have similar brightness and proportions, the app "
             "keeps the higher-ranked one on the shortlist."),
            ("How many photos are picked?",
             "Max suggestions sets the upper limit for each scan. You may get fewer "
             "suggestions if too few photos pass the checks. You can manually add more."),
            ("Exclude people before copying",
             "Choose Exclude People to check faces in Selected. Pick faces, then review "
             "matching photos, including group shots. This checks who appears in the "
             "photo. It cannot tell who sent it. Undo restores the whole batch."),
            ("You make the final choice",
             "Selected includes automatic picks and photos you add. In Needs Review, "
             "choose Select or Exclude for each photo. You can restore readable photos "
             "from Excluded. Only Selected photos are copied. Originals stay in place."),
        )
        for heading, body in sections:
            guide.insert("end", heading + "\n", "heading")
            guide.insert("end", body + "\n")
        guide.configure(state="disabled")
        guide.yview_moveto(0)
        close.focus_set()

    def choose(self):
        path = filedialog.askdirectory(title="Choose your photo folder", mustexist=True)
        if path and Path(path) != self.source:
            self.source = Path(path)
            self.source_text.set(path)
            self.photos.clear()
            self.selected.clear()
            self.review.clear()
            self.history.clear()
            self.status.set("Ready to scan.")
            self.view.set("All Photos")
            self.reset_view()

    def start_scan(self):
        if self.source is None or self.job is not None:
            return
        try:
            limit = int(self.limit.get())
            if not 1 <= limit <= 10000:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Max suggestions", "Enter a number from 1 to 10,000.")
            return

        if self.history and not messagebox.askyesno(
            "Rescan folder?", "A completed rescan will replace your manual selection."
        ):
            return
        self.cancel.clear()
        self.status.set("Finding photos…")
        self.job_kind = "scan"
        self.job = self.executor.submit(
            scan, self.source, self.recursive.get(), limit, self.cancel, self.events
        )
        self.render()

    def cancel_scan(self):
        self.cancel.set()
        self.status.set("Cancelling scan…")
        self.cancel_button.state(["disabled"])

    def start_people(self):
        if self.job is not None or not self.selected:
            return
        self.cancel.clear()
        self.status.set("Looking for faces in selected photos…")
        self.job_kind = "people"
        paths = [photo.path for photo in self.photos if photo.path in self.selected]
        self.job = self.executor.submit(find_people, paths, self.cancel, self.events)
        self.render()

    def exclude_people(self, paths):
        removed = self.selected.intersection(paths)
        if removed:
            self.history.append((removed, "Selected"))
            self.selected.difference_update(removed)
            self.status.set(f"Removed {len(removed):,} from selection. Undo restores these photos.")
            self.view.set("Selected")
            self.reset_view()

    def start_export(self):
        if self.job is not None or not self.selected:
            return
        parent = filedialog.askdirectory(title="Where should the new folder go?")
        if not parent:
            return
        if not messagebox.askyesno(
            "Copy selected photos?",
            f"Copy {len(self.selected):,} selected photos into a new folder inside:\n\n{parent}",
        ):
            return
        paths = [photo.path for photo in self.photos if photo.path in self.selected]
        self.status.set("Preparing export…")
        self.job_kind = "export"
        self.job = self.executor.submit(export_photos, Path(parent), paths, self.events)
        self.render()

    def open_output(self):
        if self.output is None:
            return
        try:
            if sys.platform == "win32":
                os.startfile(str(self.output))
            else:
                command = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([command, str(self.output)])
        except OSError as error:
            messagebox.showerror("Could not open folder", f"{self.output}\n\n{error}")

    def poll(self):
        latest = None
        while True:
            try:
                latest = self.events.get_nowait()
            except queue.Empty:
                break
        if latest and not self.cancel.is_set():
            self.status.set(latest)

        if self.job is not None and self.job.done():
            job, self.job = self.job, None
            try:
                result = job.result()
                if self.job_kind == "people":
                    groups, previews, skipped = result
                    if self.cancel.is_set():
                        self.status.set("Face search cancelled. Selection unchanged.")
                    elif groups:
                        self.status.set("Face search complete. Review Selected before copying.")
                        review_people(self.window, groups, previews, skipped, self.exclude_people)
                    else:
                        self.status.set(f"No faces found. {skipped} photos could not be checked. Selection unchanged.")
                    self.cancel.clear()
                elif self.job_kind == "scan":
                    if self.cancel.is_set():
                        self.status.set("Scan cancelled.")
                    else:
                        self.photos, warning = result
                        self.selected = {photo.path for photo in self.photos if photo.suggested}
                        self.review = {photo.path for photo in self.photos if photo.needs_review}
                        self.history.clear()
                        self.view.set("All Photos")
                        self.canvas.yview_moveto(0)
                        summary = f"Found {len(self.photos):,} photos."
                        self.status.set(f"{summary} {warning}" if warning else summary)
                    self.cancel.clear()
                else:
                    self.output, copied, errors = result
                    self.status.set(f"Copied {copied:,} photos to {self.output}")
                    if errors:
                        self.show_errors(errors)
            except Exception as error:
                self.cancel.clear()
                self.status.set("The operation failed.")
                messagebox.showerror("Operation failed", str(error))
            self.render()

        if not self.closing:
            self.window.after(100, self.poll)

    def show_errors(self, errors):
        dialog = tk.Toplevel(self.window)
        dialog.title("Export issues")
        text = tk.Text(dialog, wrap="word", width=85, height=14)
        text.pack(fill="both", expand=True, padx=12, pady=12)
        text.insert("1.0", "\n\n".join(errors))
        text.configure(state="disabled")

    def photo_state(self, photo):
        if photo.path in self.selected:
            return "Selected"
        if photo.path in self.review:
            return "Needs Review"
        return "Excluded"

    def toggle(self, photo, exclude=False):
        if self.job is not None or not photo.readable:
            return
        previous = self.photo_state(photo)
        self.history.append(({photo.path}, previous))
        self.review.discard(photo.path)
        if previous == "Selected" or exclude:
            self.selected.discard(photo.path)
        else:
            self.selected.add(photo.path)
        self.render()

    def undo(self):
        if self.job is not None or not self.history:
            return
        paths, previous = self.history.pop()
        if previous == "Selected":
            self.selected.update(paths)
        else:
            self.selected.difference_update(paths)
            if previous == "Needs Review":
                self.review.update(paths)
        self.status.set("Last selection change undone.")
        self.render()

    def reset_view(self):
        self.canvas.yview_moveto(0)
        self.render()

    def wheel(self, event):
        widget = self.window.winfo_containing(event.x_root, event.y_root)
        if widget == self.scrollbar:
            return
        while widget and widget != self.canvas.master:
            widget = widget.master
        if not widget:
            return
        if event.num in (4, 5):
            pixels = -80 if event.num == 4 else 80
        else:
            pixels = -event.delta * (4 if sys.platform == "darwin" else 0.75)
        height = max(1, self.rows * self.row_height)
        self.canvas.yview_moveto((self.canvas.canvasy(0) + pixels) / height)

    @staticmethod
    def preview_image(path, size):
        try:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source)
                image.thumbnail(size, Image.Resampling.LANCZOS)
                return image.convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            return None

    def preview(self, photo):
        dialog = tk.Toplevel(self.window)
        dialog.title(photo.path.name)
        max_width = min(900, self.window.winfo_screenwidth() - 120)
        max_height = min(650, self.window.winfo_screenheight() - 220)
        image = self.preview_image(photo.path, (max_width, max_height))
        if image is not None:
            image = ImageTk.PhotoImage(image, master=dialog)
            label = ttk.Label(dialog, image=image)
            label.image = image
        else:
            label = ttk.Label(dialog, text="Preview unavailable.")
        label.pack(padx=12, pady=12)
        ttk.Label(dialog, text=photo.path.name, wraplength=700).pack(padx=12)
        ttk.Label(dialog, text=f"Scan result: {photo.reason}", wraplength=700).pack(padx=12, pady=(4, 12))

    def render(self):
        busy = self.job is not None
        counts = {
            "All Photos": len(self.photos),
            "Selected": len(self.selected),
            "Needs Review": len(self.review),
            "Excluded": len(self.photos) - len(self.selected) - len(self.review),
        }
        for label, button in self.filters.items():
            button.configure(text=f"{label}  ({counts[label]:,})")
        view = self.view.get()
        self.visible = self.photos if view == "All Photos" else [
            photo for photo in self.photos if self.photo_state(photo) == view
        ]
        self.layout()
        self.draw_cards(refresh=True)

        self.cancel_button.configure(text="Cancel Search" if busy and self.job_kind == "people" else "Cancel Scan")
        for button, enabled in (
            (self.choose_button, not busy),
            (self.scan_button, self.source is not None and not busy),
            (self.cancel_button, busy and self.job_kind in ("scan", "people") and not self.cancel.is_set()),
            (self.people_button, bool(self.selected) and not busy),
            (self.undo_button, bool(self.history) and not busy),
            (self.copy_button, bool(self.selected) and not busy),
            (self.open_button, self.output is not None),
        ):
            button.state(["!disabled"] if enabled else ["disabled"])

    def layout(self, event=None):
        width = self.canvas.winfo_width()
        first = int(self.canvas.canvasy(0) // self.row_height) * self.columns
        columns = max(1, width // 208)
        self.rows = (len(self.visible) + columns - 1) // columns
        self.canvas.configure(scrollregion=(0, 0, width, self.rows * self.row_height))
        if columns != self.columns:
            self.columns = columns
            self.canvas.yview_moveto((first // columns) / max(1, self.rows))
        self.canvas.delete("empty")
        if not self.visible:
            message = {
                "Selected": "No photos selected. Choose photos from All Photos to add them here.",
                "Needs Review": "No photos left to review.",
                "Excluded": "No photos excluded.",
            }.get(self.view.get(), "No photos in this view.")
            if not self.photos and not self.source:
                message = self.source_text.get()
            elif not self.photos and self.job:
                message = "Scanning photos…"
            elif not self.photos:
                message = "Click Scan Photos to browse this folder."
            self.canvas.create_text(width // 2, 60, tags="empty", text=message)
        if event:
            self.draw_cards()

    def on_scroll(self, start, end):
        self.scrollbar.set(start, end)
        self.draw_cards()

    def create_card(self, photo):
        frame = tk.Frame(self.canvas, highlightthickness=2, background="white")
        item = self.canvas.create_window(0, 0, anchor="nw", window=frame)
        badge = tk.Label(frame, font="TkHeadingFont", pady=4)
        badge.pack(fill="x")
        actions = ttk.Frame(frame)
        actions.pack(side="bottom", fill="x", padx=5, pady=5)
        toggle = ttk.Button(actions, command=lambda: self.toggle(photo))
        toggle.pack(side="left", expand=True, fill="x")
        exclude = ttk.Button(actions, text="Exclude", command=lambda: self.toggle(photo, exclude=True))
        holder = ttk.Frame(frame, height=126)
        holder.pack(fill="x", padx=5, pady=4)
        holder.pack_propagate(False)
        preview = ttk.Button(holder, text="Loading…", command=lambda: self.preview(photo))
        preview.pack(fill="both", expand=True)
        name = photo.path.name
        ttk.Label(frame, text=name if len(name) <= 26 else name[:23] + "…",
                  background="white", foreground="#172435").pack()
        reason = ttk.Label(frame, wraplength=185, justify="center", background="white", foreground="#475569")
        reason.pack(pady=3)
        return PhotoCard(item, frame, photo, preview, badge, toggle, exclude, reason)

    def update_card(self, card):
        photo = card.photo
        state = self.photo_state(photo)
        ink, tint = CARD_COLORS[state]
        card.frame.configure(highlightbackground=ink, highlightcolor=ink)
        card.badge.configure(text=state, background=tint, foreground=ink)
        reason = photo.reason
        if photo.suggested:
            reason = reason.removeprefix("Suggested: ")
            if state == "Excluded":
                reason = "Removed from your selection."
        elif photo.needs_review and state != "Needs Review":
            reason = reason.removeprefix("Needs manual review. ").removeprefix("Needs review. ")
        card.reason.configure(text=reason)
        action = "Remove" if state == "Selected" else "Select"
        card.toggle.configure(text=action if photo.readable else "Unreadable")
        disabled = self.job is not None or not photo.readable
        card.toggle.state(["disabled"] if disabled else ["!disabled"])
        if state == "Needs Review":
            card.exclude.pack(side="left", expand=True, fill="x", padx=(4, 0))
            card.exclude.state(["disabled"] if disabled else ["!disabled"])
        else:
            card.exclude.pack_forget()

    def draw_cards(self, refresh=False):
        # Only keep widgets and decoded images for the viewport and one extra row.
        top = max(0, int(self.canvas.canvasy(0)))
        bottom = top + self.canvas.winfo_height()
        start = (top // self.row_height) * self.columns
        stop = (bottom // self.row_height + 2) * self.columns
        indices = range(start, min(stop, len(self.visible)))
        for index, card in list(self.cards.items()):
            if index not in indices or card.photo is not self.visible[index]:
                self.canvas.delete(card.item)
                card.frame.destroy()
                del self.cards[index]

        width = self.canvas.winfo_width() // self.columns
        for index in indices:
            photo = self.visible[index]
            row, col = divmod(index, self.columns)
            if index not in self.cards:
                self.cards[index] = self.create_card(photo)
                self.update_card(self.cards[index])
            elif refresh:
                self.update_card(self.cards[index])
            card = self.cards[index]
            self.canvas.coords(card.item, col * width + 4, row * self.row_height + 4)
            self.canvas.itemconfigure(card.item, width=width - 8, height=self.row_height - 8)
        if self.pending is None:
            self.load_thumbnail()

    def load_thumbnail(self):
        # Keep a single decode in flight so fast scrolling skips obsolete work.
        if self.pending:
            future, button = self.pending
            if future.done():
                self.pending = None
                if button.winfo_exists():
                    try:
                        image = future.result()
                    except Exception:
                        image = None
                    if image is None:
                        button.configure(text="Preview unavailable", state="disabled")
                    else:
                        button.image = ImageTk.PhotoImage(image, master=self.window)
                        button.configure(image=button.image, text="")
        if self.pending is None:
            for card in self.cards.values():
                button = card.preview
                if button.cget("text") == "Loading…":
                    future = self.thumbnail_worker.submit(self.preview_image, card.photo.path, (180, 110))
                    self.pending = future, button
                    break
        if self.pending:
            self.window.after(12, self.load_thumbnail)

    def close(self):
        if self.job is not None and self.job_kind == "export":
            messagebox.showinfo("Export in progress", "Wait for the current export to finish.")
            return
        self.closing = True
        self.cancel.set()
        self.thumbnail_worker.shutdown(wait=False, cancel_futures=True)
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.window.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Gallery(window)
    window.mainloop()
