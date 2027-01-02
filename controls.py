"""Scan setup and background task feedback for the photo picker."""
import math
import re
import time
import tkinter as tk
from pathlib import Path
from tkinter import font

from PIL import Image, ImageDraw, ImageTk

from overlay import Overlay
from theme import BLUE, INK, LINE, MUTED, PANEL, SOFT, WHITE, Button, clipped, icon, rounded, ui_font


def scan_settings(gallery, source: Path | None):
    parent = gallery.window
    title = "Scan photos" if source else "Scan settings"
    dialog = Overlay(parent, 500, 388 if source else 330)
    body = tk.Frame(dialog, bg=WHITE)
    body.pack(fill="both", expand=True, padx=24, pady=8)
    tk.Label(body, bg=WHITE, fg=INK, font=ui_font(26, True), text=title).pack(anchor="w")
    if source:
        face = font.Font(dialog, font=ui_font(14))
        path = tk.Label(body, bg=PANEL, fg=INK, anchor="w", font=face, padx=12, pady=10,
                        text=clipped(str(source), face, 390))
        path.image = icon("folder", 19, BLUE)
        path.configure(image=path.image, compound="left", text="   " + path["text"])
        path.pack(fill="x", pady=(14, 0))

    def row(title, description):
        frame = tk.Frame(body, bg=WHITE)
        frame.pack(fill="x", pady=(20, 0))
        left = tk.Frame(frame, bg=WHITE)
        left.pack(side="left")
        tk.Label(left, text=title, bg=WHITE, fg=INK, font=ui_font(15, True)).pack(anchor="w")
        tk.Label(left, text=description, bg=WHITE, fg=MUTED, font=ui_font(13)).pack(anchor="w")
        return frame

    recursive = tk.BooleanVar(dialog, gallery.recursive.get())
    limit = tk.StringVar(dialog, gallery.limit.get())

    def flip():
        recursive.set(not recursive.get())
        switch.configure(text="On" if recursive.get() else "Off",
                         kind="primary" if recursive.get() else "secondary",
                         icon="check" if recursive.get() else "minus")

    folder_row = row("Include subfolders", "Look inside nested albums too.")
    switch = Button(folder_row, "On" if recursive.get() else "Off", flip, height=34,
                    kind="primary" if recursive.get() else "secondary",
                    icon="check" if recursive.get() else "minus")
    switch.pack(side="right")
    tk.Frame(body, height=1, bg=LINE).pack(fill="x", pady=(17, 0))
    max_row = row("Max suggestions", "You can add more photos by hand.")

    def step(amount):
        try:
            n = int(limit.get())
        except ValueError:
            n = 50
        limit.set(str(min(10000, max(1, n+amount))))

    Button(max_row, "", lambda: step(1), height=32, icon="plus").pack(side="right")
    field = tk.Entry(max_row, textvariable=limit, font=ui_font(16, True), fg=INK, bd=0, width=6,
                     highlightthickness=1, highlightbackground=LINE, highlightcolor=BLUE, justify="center")
    field.pack(side="right", padx=6, ipady=5)
    field.bind("<Up>", lambda e: step(1))
    field.bind("<Down>", lambda e: step(-1))
    Button(max_row, "", lambda: step(-1), height=32, icon="minus").pack(side="right")
    error = tk.Label(body, bg=WHITE, fg="#9b364a", font=ui_font(13, True))
    error.pack(anchor="e", pady=(6, 0))

    def confirm():
        try:
            count = int(limit.get())
            if not 1 <= count <= 10000:
                raise ValueError
        except ValueError:
            error.configure(text="Enter a number from 1 to 10,000.")
            field.focus_set()
            field.select_range(0, "end")
            return
        gallery.limit.set(str(count))
        gallery.recursive.set(recursive.get())
        dialog.destroy()
        if source:
            gallery.start_scan(source)

    actions = tk.Frame(body, bg=WHITE)
    actions.pack(side="bottom", fill="x")
    label = "Save settings" if source is None else "Rescan folder" if source == gallery.source else "Start scan"
    Button(actions, label, confirm, kind="primary", icon="check" if not source else "arrow").pack(side="right")
    Button(actions, "Cancel", dialog.destroy, kind="ghost").pack(side="right", padx=8)
    field.bind("<Return>", lambda e: confirm())
    dialog.focus_set()


class Filmstrip(tk.Canvas):
    """Keep Tk images on the UI thread and slide new previews in from the left."""

    def __init__(self, parent, previews):
        super().__init__(parent, width=444, height=82, bg=WHITE, highlightthickness=0)
        self.previews = previews
        self.filename = None
        self.cards = []
        self.slide_start = None
        self.border = ImageTk.PhotoImage(rounded(Image.new("RGB", (108, 80), BLUE), 13))

    def advance(self, now):
        if self.slide_start is None:
            if not self.previews:
                return False
            self.filename, image = self.previews.popleft()
            thumb = ImageTk.PhotoImage(rounded(image, 10))
            self.delete("highlight")
            self.create_image(-58, 41, image=self.border, tags="highlight")
            self.cards.insert(0, (self.create_image(-58, 41, image=thumb), thumb))
            self.slide_start = now

        fraction = min(1, (now - self.slide_start) / .32)
        # Center partial rows. Reveal the first photo immediately, then
        # shift existing photos half a slot until the row is full.
        count = len(self.cards)
        target = 222 - 56 * (min(count, 4) - 1)
        travel = 0 if count == 1 else 56 if count <= 4 else 112
        x = target - round(travel * (1 - fraction) ** 3)
        self.coords("highlight", x, 41)
        for i, (item, _) in enumerate(self.cards):
            self.coords(item, x + 112 * i, 41)
        if fraction == 1:
            self.slide_start = None
            if len(self.cards) > 4:
                self.delete(self.cards.pop()[0])
        return True


def progress_ring(start, sweep):
    """Draw clockwise at 4x resolution, then filter the edges and round caps."""
    scale = 4
    size = 76 * scale
    frame = Image.new("RGB", (size, size), WHITE)
    draw = ImageDraw.Draw(frame)
    bounds = (2 * scale, 2 * scale, size - 2 * scale - 1, size - 2 * scale - 1)
    draw.ellipse(bounds, outline=SOFT, width=6 * scale)
    if sweep > 0:
        draw.arc(bounds, start, start + sweep, fill=BLUE, width=6 * scale)
        for angle in (start, start + sweep):
            radians = math.radians(angle)
            x = round(scale * (38 + 33 * math.cos(radians)))
            y = round(scale * (38 + 33 * math.sin(radians)))
            radius = 3 * scale
            draw.ellipse((x - radius, y - radius, x + radius - 1, y + radius - 1), fill=BLUE)
    return frame.resize((76, 76), Image.Resampling.LANCZOS)


class Progress:
    """One modal for scans, face matching and export, with real per-file progress."""

    def __init__(self, gallery):
        kind = gallery.job_kind
        title = {"scan": "Scanning photos", "people": "Finding people",
                 "export": "Copying photos"}[kind]
        self.started = time.monotonic()
        self.target = self.shown = 0
        self.strip = None
        self.dialog = dialog = Overlay(gallery.window, 496, 242)
        header = tk.Frame(dialog, bg=WHITE)
        header.pack(fill="x", padx=26, pady=(14, 12))
        self.ring = ring = tk.Canvas(header, width=76, height=76, bg=WHITE, highlightthickness=0)
        ring.pack(side="left", padx=(0, 18))
        self.arc = ring.create_image(38, 38)
        self.last_arc = None
        self.last_tick = self.started
        self.symbol = icon({"scan": "search", "people": "people", "export": "copy"}[kind], 26, BLUE)
        self.image = ring.create_image(38, 38, image=self.symbol)
        self.percent = ring.create_text(38, 38, fill=BLUE, font=ui_font(18, True))
        tk.Label(header, text=title, bg=WHITE, fg=INK, font=ui_font(23, True)).pack(
            anchor="w", pady=(8, 2))
        self.stage = tk.Label(header, bg=WHITE, fg=BLUE, font=ui_font(14, True))
        self.stage.pack(anchor="w")
        self.face = font.Font(dialog, font=ui_font(14))
        self.caption_face = font.Font(dialog, font=ui_font(13, True))
        self.detail = tk.Label(dialog, font=self.face, bg=WHITE, fg=MUTED, anchor="w")
        self.detail.pack(fill="x", padx=26)
        if kind == "scan":
            self.strip = Filmstrip(dialog, gallery.previews)
        self.divider = tk.Frame(dialog, bg=LINE, height=1)
        self.divider.pack(fill="x", padx=26, pady=(18, 0))
        self.elapsed = tk.Label(dialog, bg=WHITE, fg=MUTED, font=ui_font(13))
        self.elapsed.pack(side="left", padx=26)

        def cancel():
            if kind != "export" and not gallery.cancel.is_set():
                gallery.cancel_scan()
                self.button.configure(state="disabled")

        if kind != "export":
            self.button = Button(dialog, "Cancel search" if kind == "people" else "Cancel scan", cancel)
            self.button.pack(side="right", padx=26)
        else:
            tk.Label(dialog, text="Originals stay in place.", bg=WHITE, fg=MUTED,
                     font=ui_font(14)).pack(side="right", padx=26)
        # A stray click outside a progress panel must not cancel a running job.
        dialog.dismiss = lambda: None
        dialog.bind("<Escape>", lambda e: cancel())
        dialog.focus_set()
        self.update(gallery.status.get())
        self.animate()

    def update(self, message):
        status, _, filename = message.partition(" — ")
        numbers = re.search(r"(\d[\d,]*) of (\d[\d,]*)$", status)
        self.target = None
        stage = "Preparing"
        detail = message
        if numbers:
            current, total = (int(n.replace(",", "")) for n in numbers.groups())
            # Workers announce the next file before processing it.
            if 1 <= current <= total:
                self.target = (current - 1) / total
                stage = f"Photo {current:,} of {total:,}"
                detail = filename or "Looking for faces in selected photos…"
        elif status.startswith("Comparing"):
            stage = "Ranking photos"
        elif status.startswith("Cancelling"):
            stage = "Stopping"
            detail = "Waiting for the current operation to finish…"
        elif status.startswith("Finding photos"):
            stage = "Reading folders"
        self.stage.configure(text=stage)
        if self.strip and self.strip.filename and self.target is not None:
            self.show_caption()
        else:
            self.detail.configure(text=clipped(detail, self.face, 435), font=self.face,
                                  anchor="w", fg=MUTED)
        self.ring.itemconfigure(self.image, state="normal" if self.target is None else "hidden")

    def show_caption(self):
        # The scanner can be several files ahead of the animated strip.
        self.detail.configure(text=clipped(self.strip.filename, self.caption_face, 435),
                              font=self.caption_face, anchor="center", fg=INK)

    def animate(self):
        now = time.monotonic()
        dt = min(now - self.last_tick, .05)
        self.last_tick = now
        seconds = now - self.started
        minutes, second = divmod(int(seconds), 60)
        self.elapsed.configure(text=f"{minutes:02}:{second:02} elapsed")
        start = (seconds * 220) % 360 - 90
        if self.target is None:
            extent, label = 100, ""
        else:
            self.shown += (self.target - self.shown) * (1 - math.exp(-dt * 10))
            if abs(self.target - self.shown) < .001:
                self.shown = self.target
            extent = min(340, max(24, 360 * self.shown))
            if self.strip is None:
                start, extent = -90, 360 * self.shown
            label = f"{int(self.shown * 100)}%"
        if self.last_arc != (start, extent):
            self.arc_image = ImageTk.PhotoImage(progress_ring(start, extent))
            self.ring.itemconfigure(self.arc, image=self.arc_image)
            self.last_arc = (start, extent)
        self.ring.itemconfigure(self.percent, text=label)
        delay = 50 if self.strip is None and self.shown == self.target else 16
        if self.strip is not None:
            previous = self.strip.filename
            moving = self.strip.advance(now)
            if moving and not self.strip.winfo_manager():
                self.strip.pack(before=self.detail, pady=(4, 12))
                self.dialog.dimensions = (496, 344)
                self.dialog._size()
            if previous != self.strip.filename and self.target is not None:
                self.show_caption()
            delay = 16 if moving else min(delay, 50)
        self.timer = self.dialog.after(delay, self.animate)

    def close(self):
        self.dialog.after_cancel(self.timer)
        self.dialog.destroy()
