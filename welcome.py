"""First-run view and sample gallery. No user images are read on startup."""
import tkinter as tk
from functools import lru_cache
from pathlib import Path
from tkinter import font

from PIL import Image, ImageDraw, ImageOps, ImageTk

from theme import BLUE, EMERALD, INK, MUTED, WHITE, Button, glyph, icon, rounded, ui_font


SAMPLES = ("Santorini", "Lake walk", "Wildflowers", "Buddy", "Sunset", "At the cafe",
           "Road trip", "First steps", "Sailing")


@lru_cache(maxsize=1)
def samples():
    with Image.open(Path(__file__).with_name("assets") / "memories.png") as sheet:
        edge = sheet.width // 3
        return [sheet.crop((x+2, y+2, x+edge-2, y+edge-2))
                for y in range(0, edge*3, edge) for x in range(0, edge*3, edge)]


def mosaic(width, height):
    art = Image.new("RGB", (width, height), WHITE)
    gap = max(8, width // 48)
    center = round(width * .38)
    edge = (width-center-2*gap) // 2
    # Stagger the three columns, with the most personal shots at eye level.
    columns = [
        (edge, [(0, 1.18), (3, 1.11), (6, .84)]),
        (center, [(1, .7), (4, 1.26), (7, .97)]),
        (edge, [(2, 1.36), (5, 1.2), (8, 1.04)]),
    ]
    x = 0
    for w, tiles in columns:
        y = (height - sum(round(w*r) for _, r in tiles) - gap*2) // 2
        for index, ratio in tiles:
            h = round(w * ratio)
            photo = ImageOps.fit(samples()[index], (w, h), Image.Resampling.LANCZOS)
            photo = rounded(photo, min(22, w // 10))
            art.paste(photo, (x, y), photo)
            if index in (3, 4, 8):
                size = max(26, min(38, width // 19))
                check = Image.new("RGBA", (size*4, size*4))
                ImageDraw.Draw(check).ellipse((1, 1, size*4-2, size*4-2), fill=EMERALD, outline=WHITE, width=9)
                check.alpha_composite(glyph("check", size*2, WHITE), (size, size))
                check = check.resize((size, size), Image.Resampling.LANCZOS)
                offset = w//15
                art.paste(check, (x+w-size-offset, y+offset), check)
            y += h+gap
        x += w+gap

    # Fade the cropped edges into the window, leaving the center untouched.
    fade = Image.new("L", (1, height))
    length = max(1, height // 6)
    fade.putdata([round(255 * max(0, 1 - min(y, height-1-y)/length)**1.5) for y in range(height)])
    art.paste(WHITE, (0, 0, width, height), fade.resize(art.size))
    return art


class Welcome(tk.Frame):
    def __init__(self, parent, choose, demo):
        super().__init__(parent, bg=WHITE)
        self.art = tk.Label(self, bg=WHITE, bd=0)
        self.art.backdrop_image = lambda: getattr(self, "artwork", None)
        self.copy = tk.Frame(self, bg=WHITE)
        self.title = tk.Label(self.copy, text="Your best photos,", bg=WHITE, fg=INK, padx=0, pady=0)
        self.subtitle = tk.Label(self.copy, text="ready to share.", bg=WHITE, fg=BLUE, padx=0, pady=0)
        self.title.pack(anchor="w")
        self.subtitle.pack(anchor="w")
        self.body = tk.Label(self.copy, bg=WHITE, fg=MUTED, justify="left", padx=0, pady=0,
                             text="Choose a folder and we’ll suggest the clearest shots, group similar photos and let you make the final pick.")
        self.body.pack(anchor="w", pady=(20, 32))
        actions = tk.Frame(self.copy, bg=WHITE)
        actions.pack(anchor="w")
        self.choose = Button(actions, "Choose folder", choose, kind="primary", height=52, size=16, icon="folder")
        self.choose.pack(side="left")
        Button(actions, "Try sample gallery", demo, kind="link", height=48, pad=12, size=15).pack(side="left", padx=(6, 0))
        self.lock = icon("lock", 16, MUTED)
        tk.Label(self.copy, image=self.lock, text="  Your photos stay on this device.",
                 font=ui_font(14), bg=WHITE, fg=MUTED, compound="left", padx=0).pack(anchor="w", pady=(24, 0))
        self.timer = None
        self.bind("<Configure>", self.layout)

    def layout(self, event):
        w, h = event.width, event.height
        if w < 400 or h < 200:
            return
        span = min(w, 1550)
        inset = (w-span)//2 + max(30, round(span * .065))
        left = max(373, int(span * .39))
        size = min(66, int(left / 8.5))
        title_width = font.Font(self, font=ui_font(size, True)).measure(self.title["text"])
        if title_width > left:
            size = int(size * left / title_width)
        self.title.configure(font=ui_font(size, True))
        self.subtitle.configure(font=ui_font(size, True))
        self.body.configure(font=ui_font(min(19, max(16, size//3))), wraplength=min(left-8, 435))
        self.copy.place(x=inset, rely=.47, anchor="w")
        width = min(span - (inset - (w-span)//2) * 2 - left - 22, round(h*1.22))
        x = w - inset - width
        self.art.place(x=x, rely=.5, anchor="w", width=width, height=h)
        if self.timer:
            self.after_cancel(self.timer)
        self.timer = self.after(85, self.paint, max(120, width), h)

    def paint(self, width, height):
        self.timer = None
        self.artwork = mosaic(width, height)
        self.image = ImageTk.PhotoImage(self.artwork, master=self)
        self.art.configure(image=self.image)

    def destroy(self):
        if self.timer:
            self.after_cancel(self.timer)
        super().destroy()
