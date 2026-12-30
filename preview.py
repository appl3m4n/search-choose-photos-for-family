"""Local, keyboard-navigable preview of the current gallery view."""

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

from theme import CARD_COLORS, INK, MUTED, SOFT, WHITE, Button, rounded, ui_font


def _render(path, size):
    """Fit the entire photo over a softly blurred wash of its own colors."""
    width, height = size
    with Image.open(path) as source:
        source.draft("RGB", (max(size),) * 2)
        image = ImageOps.exif_transpose(source)
        scale = min(max(1, width - 64) / image.width, max(1, height - 56) / image.height)
        fitted = tuple(max(1, round(d * scale)) for d in image.size)
        image = image.resize(fitted, Image.Resampling.LANCZOS, reducing_gap=3)
        if "A" in image.getbands() or "transparency" in image.info:
            paper = Image.new("RGB", fitted, WHITE)
            paper.paste(image, mask=image.convert("RGBA").getchannel("A"))
            image = paper
        else:
            image = image.convert("RGB")

    # Blur, tint and shadow at low resolution, keeping only the photo sharp.
    small = max(1, width // 8), max(1, height // 8)
    colors = image.resize(small, Image.Resampling.BILINEAR)
    colors = colors.filter(ImageFilter.GaussianBlur(max(5, min(small) // 6)))
    wash = Image.linear_gradient("L").point(lambda v: 202 - 0.32 * v).resize(small)
    colors.paste((249, 251, 255), (0, 0, *small), wash)
    x, y = (width - image.width) // 2, (height - image.height) // 2
    shadow = Image.new("L", small)
    ImageDraw.Draw(shadow).rounded_rectangle(
        (x // 8, y // 8 + 1, (x + image.width) // 8, (y + image.height) // 8 + 1),
        radius=2, fill=72,
    )
    colors.paste((16, 29, 55), (0, 0, *small), shadow.filter(ImageFilter.GaussianBlur(1.8)))
    stage = colors.resize(size, Image.Resampling.BICUBIC)
    photo = rounded(image, min(18, min(fitted) // 4))
    stage.paste(photo, (x, y), photo)
    return stage


class _Stage(tk.Label):
    """Decode off the UI thread, displaying only the latest requested photo."""

    def __init__(self, parent):
        super().__init__(parent, bg=SOFT, fg=MUTED, font=ui_font(15), bd=0, padx=0, pady=0)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.timer = self.pending = self.path = None
        self.bind("<Configure>", self.schedule)

    def show(self, path):
        self.path = path
        self.configure(image="", text="Opening photo…")
        self.image = None
        self.schedule()
        self.focus_set()

    def schedule(self, event=None):
        if self.timer is not None:
            self.after_cancel(self.timer)
        if self.pending is not None:
            self.pending.cancel()
        self.timer = self.after(75 if event else 10, self.load)

    def load(self):
        self.timer = None
        size = self.winfo_width(), self.winfo_height()
        if min(size) > 1 and self.path:
            self.pending = self.worker.submit(_render, self.path, size)
            self.poll()

    def poll(self):
        if not self.pending.done():
            self.timer = self.after(16, self.poll)
            return
        self.timer = None
        try:
            image = self.pending.result()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            self.configure(image="", text="Preview unavailable")
        else:
            self.image = ImageTk.PhotoImage(image, master=self)
            self.configure(image=self.image, text="")
        self.pending = None

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()


def show_preview(gallery, photo):
    # Keep navigation stable even when a decision removes a filtered item.
    photos = tuple(gallery.visible)
    index = photos.index(photo)
    parent = gallery.window
    dialog = tk.Toplevel(parent, bg=WHITE)
    dialog.transient(parent)
    width = min(max(940, parent.winfo_width()), dialog.winfo_screenwidth() - 64)
    height = min(max(680, parent.winfo_height()), dialog.winfo_screenheight() - 110)
    x = max(0, parent.winfo_rootx() + (parent.winfo_width() - width) // 2)
    y = max(0, parent.winfo_rooty() + (parent.winfo_height() - height) // 2 - 30)
    dialog.geometry(f"{width}x{height}+{x}+{y}")
    dialog.minsize(580, 420)

    header = tk.Frame(dialog, bg=WHITE, padx=20, pady=14)
    header.pack(fill="x")
    def close():
        dialog.destroy()
        grid = gallery.library.grid_view
        grid.focus_set()
        grid.reveal(photos[index])

    Button(header, "", close, icon="close", height=36).pack(side="left")
    forward = Button(header, "", lambda: move(1), icon="arrow", height=36)
    forward.pack(side="right")
    position = tk.Label(header, bg=WHITE, fg=MUTED, font=ui_font(14, True))
    position.pack(side="right", padx=12)
    back = Button(header, "", lambda: move(-1), icon="back", height=36)
    back.pack(side="right")
    name = tk.Label(header, bg=WHITE, fg=INK, font=ui_font(17, True), anchor="w")
    name.pack(side="left", fill="x", expand=True, padx=16)

    footer = tk.Frame(dialog, bg=WHITE, padx=24, pady=18)
    footer.pack(side="bottom", fill="x")
    actions = tk.Frame(footer, bg=WHITE)
    actions.pack(side="right", padx=(16, 0))
    select = Button(actions, "Select", lambda: decide(), icon="check", kind="primary")
    remove = Button(actions, "Remove", lambda: decide(), icon="minus")
    exclude = Button(actions, "Exclude", lambda: decide(True), icon="close")
    details = tk.Frame(footer, bg=WHITE)
    details.pack(side="left", fill="x", expand=True)
    status = tk.Label(details, bg=WHITE, font=ui_font(15, True))
    status.pack(anchor="w")
    reason = tk.Label(details, bg=WHITE, fg=MUTED, font=ui_font(14), justify="left")
    reason.pack(anchor="w", pady=(3, 0))
    details.bind("<Configure>", lambda e: reason.configure(wraplength=max(1, e.width - 6)))
    stage = _Stage(dialog)
    stage.pack(fill="both", expand=True)

    def refresh_actions():
        current = photos[index]
        state = gallery.photo_state(current)
        status.configure(text=f"●  {state}", fg=CARD_COLORS[state][0])
        enabled = "normal" if current.readable and gallery.job is None else "disabled"
        for action in (select, remove, exclude):
            action.pack_forget()
            action.configure(state=enabled)
        (remove if state == "Selected" else select).pack(side="right")
        if state == "Needs Review":
            exclude.pack(side="right", padx=(0, 8))

    def decide(excluding=False):
        current = photos[index]
        if current.readable and gallery.job is None:
            gallery.toggle(current, exclude=excluding)
            refresh_actions()
        stage.focus_set()

    def move(step):
        nonlocal index
        if not 0 <= index + step < len(photos):
            return
        index += step
        current = photos[index]
        dialog.title(current.path.name)
        name.configure(text=current.path.name)
        reason.configure(text=f"Scan result  ·  {current.reason}")
        position.configure(text=f"{index + 1:,} of {len(photos):,}")
        back.configure(state="normal" if index else "disabled")
        forward.configure(state="normal" if index + 1 < len(photos) else "disabled")
        refresh_actions()
        stage.show(current.path)

    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda e: close())
    dialog.bind("<Left>", lambda e: move(-1))
    dialog.bind("<Right>", lambda e: move(1))
    dialog.bind("<space>", lambda e: decide() if e.widget in (stage, dialog) else None)
    dialog.grab_set()
    move(0)
    return dialog
