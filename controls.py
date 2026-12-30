"""Scan setup and background task feedback for the photo picker."""
import re
import tkinter as tk
from pathlib import Path
from tkinter import font, messagebox, ttk

from theme import BLUE, INK, LINE, MUTED, PANEL, SOFT, WHITE, Button, clipped, icon, ui_font


def dialog_for(parent, title, width, height):
    dialog = tk.Toplevel(parent, bg=WHITE)
    dialog.title(title)
    dialog.transient(parent)
    x = parent.winfo_rootx() + (parent.winfo_width()-width)//2
    y = parent.winfo_rooty() + (parent.winfo_height()-height)//2
    dialog.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
    dialog.resizable(False, False)
    dialog.grab_set()
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    return dialog


def scan_settings(gallery, source: Path | None):
    parent = gallery.window
    title = "Scan photos" if source else "Scan settings"
    dialog = dialog_for(parent, title, 500, 399 if source else 338)
    body = tk.Frame(dialog, bg=WHITE)
    body.pack(fill="both", expand=True, padx=28, pady=22)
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

    def confirm():
        try:
            count = int(limit.get())
            if not 1 <= count <= 10000:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Max suggestions", "Enter a number from 1 to 10,000.", parent=dialog)
            field.focus_set()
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


class Progress:
    """One modal for scans, face matching and export, with real per-file progress."""

    def __init__(self, gallery):
        kind = gallery.job_kind
        title = {"scan": "Scanning photos", "people": "Finding people",
                 "export": "Copying photos"}[kind]
        self.dialog = dialog = dialog_for(gallery.window, title, 496, 238)
        tk.Label(dialog, text=title, bg=WHITE, fg=INK, font=ui_font(24, True)).pack(
            anchor="w", padx=26, pady=(22, 8))
        self.face = font.Font(dialog, font=ui_font(14))
        self.detail = tk.Label(dialog, font=self.face, bg=WHITE, fg=MUTED, anchor="w")
        self.detail.pack(fill="x", padx=26)
        style = ttk.Style(dialog)
        style.configure("Photo.Horizontal.TProgressbar", troughcolor=SOFT, background=BLUE)
        self.bar = ttk.Progressbar(dialog, mode="indeterminate", style="Photo.Horizontal.TProgressbar")
        self.bar.pack(fill="x", padx=28, pady=(18, 12))
        self.bar.start(14)
        self.percent = tk.Label(dialog, bg=WHITE, fg=BLUE, font=ui_font(16, True))
        self.percent.pack(side="left", padx=26)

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
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.bind("<Escape>", lambda e: cancel())
        dialog.focus_set()
        self.update(gallery.status.get())

    def update(self, message):
        self.detail.configure(text=clipped(message, self.face, 435))
        numbers = re.search(r"([\d,]+) of ([\d,]+)", message)
        if numbers:
            current, total = (int(n.replace(",", "")) for n in numbers.groups())
            self.bar.stop()
            self.bar.configure(mode="determinate", maximum=total, value=current)
            self.percent.configure(text=f"{current/total:.0%}")
        elif str(self.bar["mode"]) == "determinate":
            self.percent.configure(text="")
            self.bar.configure(mode="indeterminate")
            self.bar.start(14)

    def close(self):
        self.bar.stop()
        self.dialog.destroy()
