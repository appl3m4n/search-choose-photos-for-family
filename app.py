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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageFilter, ImageOps, ImageStat, ImageTk

from family_relevance import load_relevance


IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
SCREENSHOT_NAME = re.compile(r"screenshot|screen[\s_-]*(?:shot|capture)", re.I)
SENSITIVE_LABELS = {
    "FEMALE_BREAST_EXPOSED",
    "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "BUTTOCKS_EXPOSED",
    "ANUS_EXPOSED",
}
PAGE_SIZE = 8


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
                break
    except Exception:
        photo.reason = "Needs manual review. The nudity check failed for this file."

    if not photo.reason:
        if relevance is None:
            photo.reason = "Needs manual review. The subject checker was unavailable."
        else:
            try:
                photo.subject, photo.reason = relevance.assess(image)
            except Exception:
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


class Gallery:
    def __init__(self, window: tk.Tk):
        self.window = window
        self.source: Path | None = None
        self.output: Path | None = None
        self.photos: list[Photo] = []
        self.selected: set[Path] = set()
        self.history: list[tuple[Path, bool]] = []
        self.thumbnails = []
        self.page = 0

        self.executor = ThreadPoolExecutor(max_workers=1)
        self.events = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.job = None
        self.job_kind = ""
        self.closing = False

        self.source_text = tk.StringVar(value="Choose a photo folder to get started.")
        self.status = tk.StringVar(value="Ready")
        self.counts = tk.StringVar()
        self.paging = tk.StringVar()
        self.view = tk.StringVar(value="All Photos")
        self.recursive = tk.BooleanVar(value=True)
        self.limit = tk.StringVar(value="50")

        window.title("Family Photo Picker")
        window.geometry("960x680")
        window.minsize(890, 640)
        window.protocol("WM_DELETE_WINDOW", self.close)

        shell = ttk.Frame(window, padding=16)
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text="Family Photo Picker", font=("TkDefaultFont", 20, "bold")).pack(
            anchor="w", pady=(0, 10)
        )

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
        for label in ("All Photos", "Suggested", "Excluded", "Selected"):
            ttk.Radiobutton(
                filters, text=label, value=label, variable=self.view,
                command=self.reset_page,
            ).pack(side="left", padx=(0, 12))
        ttk.Label(filters, textvariable=self.counts).pack(side="right")

        self.grid = ttk.Frame(shell)
        self.grid.pack(fill="both", expand=True, pady=10)
        for column in range(4):
            self.grid.columnconfigure(column, weight=1, uniform="cards")

        actions = ttk.Frame(shell)
        actions.pack(fill="x")
        self.previous_button = self.button(actions, "Previous", lambda: self.turn_page(-1))
        ttk.Label(actions, textvariable=self.paging).pack(side="left", padx=8)
        self.next_button = self.button(actions, "Next", lambda: self.turn_page(1))
        self.undo_button = self.button(actions, "Undo", self.undo)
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

    def choose(self):
        path = filedialog.askdirectory(title="Choose your photo folder", mustexist=True)
        if path and Path(path) != self.source:
            self.source = Path(path)
            self.source_text.set(path)
            self.photos.clear()
            self.selected.clear()
            self.history.clear()
            self.status.set("Ready to scan.")
            self.view.set("All Photos")
            self.reset_page()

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
                if self.job_kind == "scan":
                    if self.cancel.is_set():
                        self.status.set("Scan cancelled.")
                    else:
                        self.photos, warning = result
                        self.selected = {photo.path for photo in self.photos if photo.suggested}
                        self.history.clear()
                        self.view.set("Suggested" if self.selected else "All Photos")
                        self.page = 0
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

    def toggle(self, photo):
        if self.job is not None or not photo.readable:
            return
        was_selected = photo.path in self.selected
        self.history.append((photo.path, was_selected))
        if was_selected:
            self.selected.remove(photo.path)
        else:
            self.selected.add(photo.path)
        self.render()

    def undo(self):
        if self.job is not None or not self.history:
            return
        path, was_selected = self.history.pop()
        if was_selected:
            self.selected.add(path)
        else:
            self.selected.discard(path)
        self.render()

    def reset_page(self):
        self.page = 0
        self.render()

    def turn_page(self, delta):
        self.page += delta
        self.render()

    @staticmethod
    def preview_image(path, size, parent):
        try:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source)
                image.thumbnail(size, Image.Resampling.LANCZOS)
                return ImageTk.PhotoImage(image.convert("RGB"), master=parent)
        except (OSError, ValueError, Image.DecompressionBombError):
            return None

    def preview(self, photo):
        dialog = tk.Toplevel(self.window)
        dialog.title(photo.path.name)
        max_width = min(900, self.window.winfo_screenwidth() - 120)
        max_height = min(650, self.window.winfo_screenheight() - 220)
        image = self.preview_image(photo.path, (max_width, max_height), dialog)
        if image is not None:
            label = ttk.Label(dialog, image=image)
            label.image = image
        else:
            label = ttk.Label(dialog, text="Preview unavailable.")
        label.pack(padx=12, pady=12)
        ttk.Label(dialog, text=photo.path.name, wraplength=700).pack(padx=12)
        ttk.Label(dialog, text=photo.reason, wraplength=700).pack(padx=12, pady=(4, 12))

    def render(self):
        for widget in self.grid.winfo_children():
            widget.destroy()
        self.thumbnails.clear()
        busy = self.job is not None
        suggested_count = sum(photo.suggested for photo in self.photos)
        self.counts.set(
            f"{len(self.photos):,} photos · {suggested_count:,} suggested"
            f" · {len(self.selected):,} selected"
        )

        view = self.view.get()
        visible = self.photos
        if view == "Suggested":
            visible = [photo for photo in self.photos if photo.suggested]
        elif view == "Excluded":
            visible = [photo for photo in self.photos if not photo.suggested]
        elif view == "Selected":
            visible = [photo for photo in self.photos if photo.path in self.selected]

        pages = max(1, (len(visible) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(self.page, 0), pages - 1)
        self.paging.set(f"Page {self.page + 1} of {pages}")
        start = self.page * PAGE_SIZE
        if not visible:
            ttk.Label(self.grid, text="No photos in this view.").grid(
                row=0, column=0, columnspan=4, pady=40
            )
        for position, photo in enumerate(visible[start:start + PAGE_SIZE]):
            card = ttk.Frame(self.grid, padding=6, relief="ridge")
            card.grid(row=position // 4, column=position % 4, sticky="nsew", padx=4, pady=4)
            image = self.preview_image(photo.path, (180, 110), self.window)
            if image is not None:
                self.thumbnails.append(image)
                ttk.Button(card, image=image, command=lambda p=photo: self.preview(p)).pack()
            else:
                ttk.Label(card, text="Preview unavailable").pack(pady=25)
            name = photo.path.name
            ttk.Label(card, text=name if len(name) <= 26 else name[:23] + "…").pack()
            ttk.Label(card, text=photo.reason, wraplength=185, justify="center").pack(pady=3)
            text = "Remove from Selection" if photo.path in self.selected else "Add to Selection"
            button = ttk.Button(card, text=text, command=lambda p=photo: self.toggle(p))
            button.pack()
            if busy or not photo.readable:
                button.state(["disabled"])

        for button, enabled in (
            (self.choose_button, not busy),
            (self.scan_button, self.source is not None and not busy),
            (self.cancel_button, busy and self.job_kind == "scan" and not self.cancel.is_set()),
            (self.previous_button, self.page > 0),
            (self.next_button, self.page + 1 < pages),
            (self.undo_button, bool(self.history) and not busy),
            (self.copy_button, bool(self.selected) and not busy),
            (self.open_button, self.output is not None),
        ):
            button.state(["!disabled"] if enabled else ["disabled"])

    def close(self):
        if self.job is not None and self.job_kind == "export":
            messagebox.showinfo("Export in progress", "Wait for the current export to finish.")
            return
        self.closing = True
        self.cancel.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.window.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Gallery(window)
    window.mainloop()