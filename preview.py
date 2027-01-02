"""Local, keyboard-navigable preview of the current gallery view."""

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

from overlay import Overlay
from theme import BLUE, CARD_COLORS, CATEGORY_ICONS, LINE, INK, MUTED, SOFT, WHITE, Button, icon, rounded, ui_font


def _render(path, size):
    """Fit the entire photo over a softly blurred wash of its own colors."""
    width, height = size
    with Image.open(path) as source:
        w, h = source.size
        if source.getexif().get(274) in (5, 6, 7, 8):
            w, h = h, w
        size_bytes = path.stat().st_size
        weight = (f"{size_bytes / 1048576:.1f} MB" if size_bytes >= 1048576
                  else f"{max(1, round(size_bytes / 1024)):,} KB")
        info = f"{w:,} × {h:,} px   ·   {source.format}   ·   {weight}"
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
    return stage, info


class _Stage(tk.Label):
    """Decode off the UI thread, displaying only the latest requested photo."""

    def __init__(self, parent):
        super().__init__(parent, bg=SOFT, fg=MUTED, font=ui_font(15), bd=0, padx=0, pady=0)
        self.info = ''
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.timer = self.pending = self.path = None
        self.bind("<Configure>", self.schedule)

    def show(self, path):
        if path == self.path:
            return
        self.info = "Reading file…"
        self.path = path
        self.configure(image="", text="Opening photoâ€¦")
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
            image, self.info = self.pending.result()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            self.info = "File details unavailable"
            self.configure(image="", text="Preview unavailable")
        else:
            self.image = ImageTk.PhotoImage(image, master=self)
            self.configure(image=self.image, text="")
        self.pending = None
        self.event_generate("<<PhotoLoaded>>")

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()


def show_preview(gallery, photo):
    # Keep navigation stable even when a decision removes a filtered item.
    photos = tuple(gallery.visible)
    index = photos.index(photo)
    groups = {}
    for item in gallery.photos:
        if item.group:
            groups.setdefault(item.group, []).append(item)
    alternatives = []
    pair_index = active = 0
    parent = gallery.window
    dialog = Overlay(parent, 1400, 980)

    header = tk.Frame(dialog, bg=WHITE, padx=16)
    header.pack(fill="x", pady=(0, 12))

    def close():
        dialog.destroy()
        grid = gallery.library.grid_view
        grid.focus_set()
        grid.reveal(current())

    Button(header, "", close, icon="close", height=36).pack(side="left")
    forward = Button(header, "", lambda: move(1), icon="arrow", height=36)
    forward.pack(side="right")
    position = tk.Label(header, bg=WHITE, fg=MUTED, font=ui_font(14, True))
    position.pack(side="right", padx=12)
    back = Button(header, "", lambda: move(-1), icon="back", height=36)
    back.pack(side="right")
    name = tk.Label(header, bg=WHITE, fg=INK, font=ui_font(17, True), anchor="w")
    name.pack(side="left", fill="x", expand=True, padx=16)

    tk.Frame(dialog, bg=LINE, height=1).pack(fill="x")
    sidebar = tk.Frame(dialog, bg=WHITE, width=286)
    sidebar.pack(side="right", fill="y")
    sidebar.pack_propagate(False)
    tk.Frame(dialog, bg=LINE, width=1).pack(side="right", fill="y")
    details = tk.Frame(sidebar, bg=WHITE, padx=16)
    details.pack(fill="both", expand=True)

    def label(size=14, color=INK, bold=False, **kwargs):
        return tk.Label(details, bg=WHITE, fg=color, font=ui_font(size, bold),
                        justify="left", anchor="w", wraplength=250, **kwargs)

    actions = tk.Frame(details, bg=WHITE)
    actions.pack(side="bottom", anchor="center", pady=10)
    select = Button(actions, "Select photo", lambda: decide(), icon="check", kind="primary", pad=12)
    remove = Button(actions, "Remove from selection", lambda: decide(), icon="minus")
    exclude = Button(actions, "Exclude", lambda: decide(True), icon="close", pad=10)
    compare = Button(details, "", lambda: toggle_compare(), icon="grid", height=36, kind="link")
    status = label(15, bold=True, padx=10, pady=5, compound="left")
    status.configure(anchor="center")
    status.pack(fill="x", pady=(14, 10))
    symbols = {key: icon(symbol, 17, CARD_COLORS[key][0])
               for key, symbol in zip(("Selected", "Needs Review", "Excluded"), ("check", "clock", "close"))}
    tk.Frame(details, bg=LINE, height=1).pack(fill="x")
    label(14, bold=True, text="File details").pack(anchor="w", pady=(10, 2))
    date = label(13, MUTED)
    date.pack(fill="x")
    info = label(13, MUTED)
    info.pack(fill="x")
    tk.Frame(details, bg=LINE, height=1).pack(fill="x", pady=10)
    label(14, bold=True, text="Scan details").pack(anchor="w")
    category = label(14, BLUE, True, compound="left", padx=8, pady=3)
    category.configure(bg=SOFT)
    category.pack(anchor="w", pady=(5, 4))
    verdict = label(13, INK, True)
    verdict.pack(fill="x")
    reason = label(14, MUTED)
    reason.pack(fill="both", expand=True, anchor="nw", pady=(2, 0))
    reason.configure(anchor="nw")

    canvas = tk.Frame(dialog, bg=WHITE)
    canvas.pack(fill="both", expand=True)
    panes, stages, captions = [], [], []
    for side in range(2):
        pane = tk.Frame(canvas, bg=WHITE)
        pane.grid_propagate(False)
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(0, weight=1)
        stage = _Stage(pane)
        stage.grid(row=0, column=0, sticky="nsew")
        caption = tk.Label(pane, font=ui_font(13, True), cursor="hand2", pady=7)
        for widget in (stage, caption):
            widget.bind("<Button-1>", lambda e, i=side: focus_shot(i))
        stage.bind("<<PhotoLoaded>>", lambda e: update_info())
        panes.append(pane)
        stages.append(stage)
        captions.append(caption)
    panes[0].place(relwidth=1, relheight=1)

    def current():
        if alternatives:
            return alternatives[pair_index] if active else preferred
        return photos[index]

    def update_info():
        info.configure(text=stages[active].info)

    def refresh_actions():
        item = current()
        state = gallery.photo_state(item)
        ink, fill = CARD_COLORS[state]
        status.configure(text=f"  {state}", image=symbols[state], fg=ink, bg=fill)
        enabled = "normal" if item.readable and gallery.job is None else "disabled"
        for action in (select, remove, exclude):
            action.pack_forget()
            action.configure(state=enabled)
        if state == "Needs Review":
            exclude.pack(side="right", padx=(6, 0))
        (remove if state == "Selected" else select).pack(side="left")
        if alternatives:
            for i, shot in enumerate((preferred, alternatives[pair_index])):
                title = "Preferred" if i == 0 else "Alternative"
                captions[i].configure(text=f"{title}  ·  {gallery.photo_state(shot)}",
                                      bg=BLUE if active == i else SOFT, fg=WHITE if active == i else INK)

    def decide(excluding=False):
        item = current()
        if item.readable and gallery.job is None:
            gallery.toggle(item, exclude=excluding)
            refresh_actions()
        stages[active].focus_set()

    def focus_shot(side):
        nonlocal active
        active = side
        item = current()
        name.configure(text=item.path.name)
        category.symbol = icon(CATEGORY_ICONS[item.category], 18, BLUE)
        category.configure(text=" " + item.category, image=category.symbol)
        decision = "Suggested" if item.suggested else "Review needed" if item.needs_review else "Not suggested"
        if item.group:
            decision += "  ·  Preferred shot" if item.path == item.group else "  ·  Similar shot"
        verdict.configure(text=decision)
        reason.configure(text=item.reason or "No scan notes available.")
        date.configure(text=item.date.strftime("%d %b %Y   ·   %H:%M") if item.date else "Date unavailable")
        update_info()
        refresh_actions()
        stages[active].focus_set()

    preferred = None

    def toggle_compare():
        nonlocal alternatives, pair_index, preferred, index
        item = current()
        if alternatives:
            alternatives = []
            if item in photos:
                index = photos.index(item)
            panes[1].place_forget()
            panes[0].place(relwidth=1, relheight=1)
            captions[0].grid_remove()
            stages[0].configure(cursor="")
        else:
            group = groups[item.group]
            preferred = next(p for p in group if p.path == item.group)
            alternatives = [p for p in group if p is not preferred]
            pair_index = alternatives.index(item) if item is not preferred else 0
            panes[0].place(relwidth=.5, relheight=1)
            panes[1].place(relx=.5, relwidth=.5, relheight=1)
            for stage, caption in zip(stages, captions):
                stage.configure(cursor="hand2")
                caption.grid(row=1, column=0, sticky="ew")
        move(0)

    def move(step):
        nonlocal index, pair_index
        offset, total = (pair_index, len(alternatives)) if alternatives else (index, len(photos))
        offset += step
        if not 0 <= offset < total:
            return
        if alternatives:
            pair_index = offset
            stages[0].show(preferred.path)
            stages[1].show(alternatives[offset].path)
            compare.configure(text="Back to single photo", icon="back")
            position.configure(text=f"Alternative {offset + 1} of {total}")
            focus_shot(1 if step or photos[index] is not preferred else 0)
        else:
            index = offset
            item = photos[index]
            stages[0].show(item.path)
            position.configure(text=f"{index + 1:,} of {total:,}")
            count = len(groups.get(item.group, ()))
            if count > 1:
                compare.configure(text=f"Compare {count} shots", icon="grid")
                compare.pack(side="bottom", fill="x", before=reason)
            else:
                compare.pack_forget()
            focus_shot(0)
        back.configure(state="normal" if offset else "disabled")
        forward.configure(state="normal" if offset + 1 < total else "disabled")

    dialog.dismiss = close
    dialog.bind("<Left>", lambda e: move(-1))
    dialog.bind("<Right>", lambda e: move(1))
    dialog.bind("<space>", lambda e: decide() if e.widget in (*stages, dialog) else None)
    move(0)
    return dialog
