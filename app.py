from __future__ import annotations

import io
import math
import multiprocessing
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageFilter, ImageOps, ImageStat

from controls import Progress, scan_settings
from family_relevance import load_relevance
from folder_picker import choose_folder
from library import Library
from overlay import Overlay, prompt
from people import find_people, review_people
from photo_dates import photo_date
from preview import show_preview
from theme import BLUE, INK, LINE, MUTED, WHITE, Button, icon, ui_font
from welcome import SAMPLES, Welcome, samples


IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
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
    date: datetime | None = None
    signature: bytes = b""
    group: Path | None = None

    @property
    def category(self):
        return {"people": "People", "person detected": "People", "gathering": "People",
                "animals": "Animals", "monuments": "Monuments", "screenshots": "Screenshots",
                "outing": "Scenery", "special occasion": "Events"}.get(self.subject, "Other")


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


def analyze(path: Path, root: Path, detector, relevance, previews=None) -> Photo:
    photo = Photo(path)
    try:
        with Image.open(path) as source:
            metadata = source.getexif()
            photo.date = photo_date(path, metadata)
            width, height = source.size
            image = ImageOps.exif_transpose(source)
            image.thumbnail((960, 960), Image.Resampling.LANCZOS)
            image = image.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        if photo.date is None:
            photo.date = photo_date(path, None)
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
    histogram = gray.histogram()
    clipped = (sum(histogram[:5]) + sum(histogram[-5:])) / (gray.width * gray.height)
    resolution = min(6, math.log2(1 + width * height / 250000))
    photo.quality = (min(sharpness, 55) + resolution - abs(photo.light - 128) * .14
                     - clipped * 24)
    photo.signature = image.resize((16, 16), Image.Resampling.BOX).tobytes()

    small = gray.resize((9, 8), Image.Resampling.LANCZOS)
    pixels = small.tobytes()
    for y in range(8):
        for x in range(8):
            start = y * 9 + x
            photo.fingerprint <<= 1
            photo.fingerprint |= int(pixels[start] > pixels[start + 1])

    if SCREENSHOT_NAME.search(str(path.relative_to(root))):
        photo.subject = "screenshots"
        photo.reason = "Likely screenshot based on its file or folder name."
        return photo

    # Encode the corrected, downscaled preview in memory for local inference.
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    try:
        detections = detector.detect(buffer.getvalue()) if detector is not None else []
        for detection in detections:
            if detection["class"] in SENSITIVE_LABELS and detection["score"] >= 0.35:
                photo.reason = "Possible nudity. Review before sharing."
                photo.needs_review = True
                break
    except Exception:
        photo.reason = "Needs manual review. The nudity check failed for this file."
        photo.needs_review = True

    if detector is None:
        photo.needs_review = True
        photo.reason = "Needs manual review. The nudity check was unavailable."

    if previews is not None and not photo.reason:
        # Publish only checked images, before the slower subject analysis.
        thumb = ImageOps.fit(image, (102, 74), method=Image.Resampling.LANCZOS)
        thumb.info.clear()
        previews.append((path.name, thumb))

    # Category assignment must never clear a safety or manual-review decision.
    reason = "Needs manual review. The subject checker was unavailable."
    if relevance is not None:
        try:
            photo.subject, reason = relevance.assess(image)
        except Exception:
            reason = "Needs manual review. The subject check failed for this file."
    if not photo.reason:
        photo.reason = reason
        photo.needs_review = reason.startswith("Needs ")
    return photo


def same_shot(photo, other):
    if abs(math.log(photo.aspect / other.aspect)) > .08:
        return False
    distance = (photo.fingerprint ^ other.fingerprint).bit_count()
    if distance > 12 or abs(photo.light - other.light) > 25:
        return False
    # Compare corresponding RGB blocks after compensating for modest exposure changes.
    # Flat images have identical gradient hashes, so require a close color match too.
    a, b = photo.signature, other.signature
    if a == b:
        return True
    if not a or not b:
        return False
    flat = min(photo.fingerprint.bit_count(), other.fingerprint.bit_count()) < 4
    shift = 0 if flat else photo.light - other.light
    tolerance = 3 if flat else (22 if distance <= 6 else 15)
    return sum((x - y - shift)**2 for x, y in zip(a, b)) <= len(a) * tolerance**2


def suggest(photos: list[Photo], limit: int, cancel: threading.Event) -> None:
    # Eligible photos take priority so an excluded file can never displace a safe pick.
    ranked = sorted((p for p in photos if p.readable),
                    key=lambda p: (bool(p.reason), -p.quality, str(p.path).casefold()))
    index = {}
    representatives = []
    for photo in ranked:
        if cancel.is_set():
            return
        bands = [(i, (photo.fingerprint >> (8*i)) & 255) for i in range(8)]
        matches = {item for band in bands for item in index.get(band, ())}
        for item in sorted(matches):
            other = representatives[item]
            if same_shot(photo, other):
                photo.group = other.group = other.path
                if not photo.reason:
                    photo.reason = f"Similar shot. Preferred photo: {other.path.name}"
                break
        else:
            for band in bands:
                index.setdefault(band, []).append(len(representatives))
            representatives.append(photo)

    candidates = [p for p in representatives if not p.reason]
    typical = median(p.quality for p in candidates) if candidates else 0
    for position, photo in enumerate(candidates):
        if position < limit:
            photo.suggested = True
            if photo.group:
                photo.reason = "Best quality score among eligible similar shots."
            elif photo.quality >= typical:
                photo.reason = "In the top half for overall image quality."
            else:
                photo.reason = "Made the shortlist. Check focus and exposure before sharing."
        else:
            photo.reason = "Outside the shortlist limit. You can still add it."
    for photo in photos:
        photo.signature = b""


class ScanOutput:
    def __init__(self, pipe):
        self.pipe = pipe

    def put(self, message):
        self.pipe.send(("status", message))

    def append(self, preview):
        self.pipe.send(("preview", preview))


def _scan_worker(pipe, root, recursive, limit):
    with pipe:
        output = ScanOutput(pipe)
        try:
            result = scan(root, recursive, limit, threading.Event(), output, previews=output)
            pipe.send(("result", result))
        except Exception as error:
            pipe.send(("error", str(error)))


def run_scan(root, recursive, limit, cancel, events, *, previews):
    # Native model initialization can hold Python's interpreter lock for seconds.
    # Keep it outside Tk's process and relay updates on the existing job thread.
    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    with reader, writer:
        worker = context.Process(target=_scan_worker, args=(writer, root, recursive, limit))
        worker.start()
        writer.close()
        try:
            while not cancel.is_set():
                if not reader.poll(.05):
                    if not worker.is_alive() and not reader.poll():
                        raise RuntimeError("The photo scanner stopped unexpectedly.")
                    continue
                kind, value = reader.recv()
                if kind == "status":
                    events.put(value)
                elif kind == "preview":
                    previews.append(value)
                elif kind == "result":
                    return value
                else:
                    raise RuntimeError(value)
            return [], None
        except EOFError as error:
            raise RuntimeError("The photo scanner stopped unexpectedly.") from error
        finally:
            if worker.is_alive():
                worker.terminate()
            worker.join()
            worker.close()


def scan(root, recursive, limit, cancel, events, *, previews=None):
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
        photos.append(analyze(path, root, detector, relevance, previews))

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
        self.review: set[Path] = set()
        self.history: list[tuple[set[Path], str]] = []
        self.visible = []
        self.demo = False
        self.sample_dir = None
        self.progress = None
        self.scanning = None

        self.executor = ThreadPoolExecutor(max_workers=1)
        self.events = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.job = None
        self.job_kind = ""
        self.closing = False

        self.status = tk.StringVar(value="")
        self.category = "All categories"
        self.view = tk.StringVar(value="All Photos")
        self.recursive = tk.BooleanVar(value=True)
        self.limit = tk.StringVar(value="50")
        self.search = tk.StringVar(value="")
        self.sort_order = "scan"

        window.title("Family Photo Picker")
        window.configure(bg=WHITE)
        width = min(1220, window.winfo_screenwidth()-60)
        height = min(800, window.winfo_screenheight()-100)
        window.geometry(f"{width}x{height}")
        window.minsize(820, 540)
        window.protocol("WM_DELETE_WINDOW", self.close)

        self.header = header = tk.Frame(window, bg=WHITE, padx=32, pady=17)
        header.pack(fill="x")
        self.logo = icon("logo", 35, BLUE)
        window.iconphoto(True, self.logo)
        tk.Label(header, text="  Family Photo Picker", image=self.logo, compound="left",
                 font=ui_font(20, True), bg=WHITE, fg=INK, padx=0).pack(side="left")
        self.choose_button = Button(header, "Choose folder", self.choose, icon="folder")
        self.settings_button = Button(header, "Scan settings", self.settings, icon="settings", kind="secondary")
        self.settings_button.pack(side="right")
        self.help_button = Button(header, "How it works", self.show_criteria, icon="help", kind="ghost")
        self.help_button.pack(side="right", padx=12)
        tk.Frame(window, bg=LINE, height=1).pack(fill="x")
        self.welcome = Welcome(window, self.choose, self.show_samples)
        self.welcome.pack(fill="both", expand=True)
        self.library = Library(window, self)
        self.search.trace_add("write", lambda *_: self.reset_view())
        self.status.trace_add("write", self.status_changed)
        window.bind("<Control-o>", lambda e: self.choose())
        window.bind("<Control-z>", lambda e: self.undo())
        window.bind("<Control-f>", lambda e: self.focus_search())
        window.bind("<F1>", lambda e: self.show_criteria())
        self.poll_timer = window.after(100, self.poll)

    def focus_search(self):
        if self.library.winfo_ismapped() and self.job is None and not self.window.grab_current():
            self.library.expand_search()

    def status_changed(self, *_):
        if self.progress:
            self.progress.update(self.status.get())
        elif not self.job:
            self.library.feedback(self.status.get())

    def settings(self):
        if self.job is None:
            scan_settings(self, None)

    def rescan(self):
        if self.source and not self.demo and self.job is None:
            scan_settings(self, self.source)

    def show_samples(self):
        if self.job is not None:
            return
        try:
            if self.sample_dir is None:
                self.sample_dir = TemporaryDirectory(prefix="photo-picker-demo-")
            folder = Path(self.sample_dir.name)
            photos = []
            for index, name in enumerate(SAMPLES):
                path = folder / f"{name}.png"
                if not path.exists():
                    samples()[index].save(path)
                chosen = index in (3, 4, 8)
                review = index in (0, 5, 6)
                reason = "Sample pick. Try removing it and choosing another." if chosen else (
                    "Sample for review. Select it or exclude it." if review else
                    "Sample exclusion. You can still add it.")
                aspect = (.86, 1.43, 1.08, .95, .8, .97, 1.45, .8, 1.2)[index]
                subject = {3: "animals", 4: "people", 5: "people", 7: "people"}.get(index, "outing")
                photos.append(Photo(path, reason=reason, aspect=aspect, suggested=chosen, subject=subject,
                                    needs_review=review, date=photo_date(path, None)))
        except OSError as error:
            prompt(self.window, "Could not open samples", str(error))
            return
        self.show_results(photos, None, "These are example picks. Choose a folder to scan your own photos.")

    def leave_samples(self):
        if not self.demo or self.job is not None:
            return
        self.library.pack_forget()
        self.library.collapse_search()
        self.library.search_area.pack_forget()
        self.choose_button.pack_forget()
        self.settings_button.pack(side="right", before=self.help_button)
        self.welcome.pack(fill="both", expand=True)
        self.demo = False
        self.photos.clear()
        self.history.clear()
        self.selected.clear()
        self.review.clear()
        self.output = None
        self.status.set("")
        self.view.set("All Photos")
        self.sort_order = "scan"
        self.search.set("")
        self.welcome.choose.focus_set()

    def show_results(self, photos, source, message):
        if self.source != source:
            self.sort_order = "scan"
        self.library.collapse_search()
        self.category = "All categories"
        self.photos, self.source = photos, source
        self.demo = source is None
        self.output = None
        self.selected = {photo.path for photo in photos if photo.suggested}
        self.review = {photo.path for photo in photos if photo.needs_review}
        self.history.clear()
        self.library.grid_view.clear_cache()
        self.view.set("All Photos")
        self.status.set(message or "")
        self.welcome.pack_forget()
        self.settings_button.pack_forget()
        self.choose_button.pack(side="right", before=self.help_button)
        self.library.search_area.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.library.pack(fill="both", expand=True)
        if self.search.get():
            self.search.set("")
        else:
            self.reset_view()

    def show_criteria(self):
        dialog = Overlay(self.window, 620, 612)
        tk.Label(dialog, text="How it works", bg=WHITE, fg=INK, font=ui_font(26, True)).pack(
            anchor="w", padx=26, pady=(6, 6))
        close = Button(dialog, "Got it", dialog.destroy, kind="primary")
        close.pack(side="bottom", anchor="e", padx=26, pady=(4, 18))
        guide = ScrolledText(dialog, wrap="word", relief="flat", bg=WHITE, fg=MUTED,
                             font=ui_font(15), padx=12, pady=4, spacing2=3)
        guide.pack(fill="both", expand=True, padx=14, pady=6)
        guide.tag_configure("heading", font=ui_font(17, True), foreground=INK, spacing1=12, spacing3=4)

        sections = (
            ("Start with a folder",
             "Choose a folder, set the maximum number of suggestions and start your scan. "
             "Your photos are checked on this device. Copy selected saves full-resolution copies in a new folder."),
            ("What gets suggested?",
             "Use All categories to browse people, animals, monuments, scenery, events and screenshots. "
             "Duplicates shows similar shots together in scan order, with the preferred version first. "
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
            ("Review photos faster",
             "Click a photo for a larger preview and its scan result. Use the arrow keys to browse, "
             "Space to change the selection and Esc to close. In the grid, press X to exclude a photo "
             "that needs review. Ctrl+F searches and Ctrl+Z undoes your last decision."),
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

    def choose(self, initial=None):
        if self.job is not None:
            return
        choose_folder(self.window, "Choose your photo folder",
                      lambda path: scan_settings(self, path), initial=initial or self.source)

    def start_scan(self, source=None):
        source = source or self.source
        if source is None or self.job is not None:
            return

        def begin():
            self.scanning = source
            self.start_job("scan", "Finding photos…", run_scan, source, self.recursive.get(),
                           int(self.limit.get()), self.cancel)

        if self.history:
            prompt(self.window, "Replace current selection?",
                   "A completed scan will replace your manual selection. Your original photos will stay in place.",
                   accept="Start scan", action=begin)
        else:
            begin()

    def start_job(self, kind, message, work, *args):
        self.cancel.clear()
        self.events = queue.SimpleQueue()
        self.job_kind = kind
        # A bounded buffer lets fast scans skip frames without queuing an album.
        self.previews = deque(maxlen=4) if kind == "scan" else None
        options = {"previews": self.previews} if kind == "scan" else {}
        self.job = self.executor.submit(work, *args, self.events, **options)
        self.status.set(message)
        self.progress = Progress(self)

    def cancel_scan(self):
        self.cancel.set()
        self.status.set("Cancelling…")

    def start_people(self):
        if self.job is not None or not self.selected:
            return
        paths = [photo.path for photo in self.photos if photo.path in self.selected]
        self.start_job("people", "Looking for faces in selected photos…", find_people, paths, self.cancel)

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
        choose_folder(self.window, "Choose a destination", self.confirm_export,
                      initial=self.output.parent if self.output else None, destination=True)

    def confirm_export(self, parent):
        paths = [photo.path for photo in self.photos if photo.path in self.selected]
        prompt(self.window, "Copy selected photos?",
               f"Copy {len(paths):,} selected photos into a new folder inside\n\n{parent}",
               accept="Copy photos", action=lambda: self.start_job(
                   "export", "Preparing export…", export_photos, parent, paths))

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
            prompt(self.window, "Could not open folder", f"{self.output}\n\n{error}")

    def poll(self):
        latest = None
        while True:
            try:
                latest = self.events.get_nowait()
            except queue.Empty:
                break
        if latest and self.job is not None and not self.cancel.is_set():
            self.status.set(latest)

        if self.job is not None and self.job.done():
            job, self.job = self.job, None
            self.progress.close()
            self.progress = None
            self.previews = None
            cancelled = self.cancel.is_set()
            self.cancel.clear()
            try:
                result = job.result()
                if cancelled:
                    self.status.set("Cancelled. Your selection is unchanged.")
                elif self.job_kind == "people":
                    groups, previews, skipped = result
                    if groups:
                        self.status.set("Face search complete. Review your selection before copying.")
                        review_people(self.window, groups, previews, skipped, self.exclude_people)
                    else:
                        self.status.set(f"No faces found. {skipped} photos could not be checked. Selection unchanged.")
                elif self.job_kind == "scan":
                    photos, warning = result
                    self.show_results(photos, self.scanning, warning)
                else:
                    self.output, copied, errors = result
                    self.status.set(f"Copied {copied:,} photos to {self.output}")
                    if errors:
                        self.show_errors(errors)
            except Exception as error:
                self.status.set("The operation failed.")
                prompt(self.window, "Operation failed", str(error))

        if not self.closing:
            self.poll_timer = self.window.after(100, self.poll)

    def show_errors(self, errors):
        dialog = Overlay(self.window, 660, 440)
        Button(dialog, "Close", dialog.destroy).pack(side="bottom", anchor="e", padx=24, pady=6)
        tk.Label(dialog, text="Some photos couldn’t be copied", bg=WHITE, fg=INK,
                 font=ui_font(22, True)).pack(anchor="w", padx=24, pady=20)
        text = ScrolledText(dialog, wrap="word", bg=WHITE, fg=MUTED, bd=0, font=ui_font(14))
        text.pack(fill="both", expand=True, padx=24, pady=12)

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
        self.render(reset=True)

    def preview(self, photo):
        if self.job is None:
            show_preview(self, photo)

    def render(self, reset=False):
        view = self.view.get()
        query = self.search.get().strip().casefold()
        filtered = [
            photo for photo in self.photos
            if (self.category in ("All categories", photo.category)
                 or (self.category == "Duplicates" and photo.group is not None))
            and (not query or query in photo.path.name.casefold() or query in photo.subject.casefold()
                 or query in photo.category.casefold())
        ]
        self.filter_counts = dict.fromkeys(self.library.tabs, 0)
        self.filter_counts["All Photos"] = len(filtered)
        self.visible = []
        for photo in filtered:
            state = self.photo_state(photo)
            self.filter_counts[state] += 1
            if view == "All Photos" or state == view:
                self.visible.append(photo)
        if self.sort_order != "scan":
            # Sort just the filtered view. Ties keep their scan ranking, and
            # missing dates trail the dated photos in either direction.
            newest = self.sort_order == "newest"
            missing = datetime.min if newest else datetime.max
            self.visible.sort(key=lambda photo: photo.date or missing, reverse=newest)
        elif self.category == "Duplicates":
            self.visible.sort(key=lambda p: (p.group, p.path != p.group, -p.quality))
        self.library.refresh(reset)

    def close(self):
        if self.job is not None and self.job_kind == "export":
            self.status.set("Please wait for copying to finish before closing the app.")
            return
        self.closing = True
        self.window.after_cancel(self.poll_timer)
        self.cancel.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.window.destroy()
        if self.sample_dir:
            self.sample_dir.cleanup()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    window = tk.Tk()
    Gallery(window)
    window.mainloop()
