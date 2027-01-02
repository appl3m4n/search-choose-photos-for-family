"""Shared colors, icons and keyboard-accessible controls for the desktop UI."""
import sys
import tkinter as tk
from functools import lru_cache
from tkinter import font

from PIL import Image, ImageDraw, ImageTk


WHITE = "#ffffff"
BLUE = "#315cf6"
EMERALD = "#008554"
INK = "#14213d"
MUTED = "#586781"
SOFT = "#edf2ff"
LINE = "#e3e8f1"
PANEL = "#f3f5f9"
CATEGORY_ICONS = {
    "All categories": "grid", "People": "people", "Animals": "paw",
    "Monuments": "monument", "Scenery": "mountains", "Events": "calendar",
    "Screenshots": "screen", "Duplicates": "layers", "Other": "dots",
}
CARD_COLORS = {
    "Selected": ("#076a45", "#e0f7ec"),
    "Needs Review": ("#934f09", "#fff1d8"),
    "Excluded": ("#9b364a", "#ffecf0"),
}


def ui_font(px=14, bold=False):
    family = {"win32": "Segoe UI", "darwin": "Helvetica Neue"}.get(sys.platform, "DejaVu Sans")
    return family, -px, "bold" if bold else "normal"


def clipped(text, face, width):
    """Truncate the middle of a path or filename, preserving the extension."""
    if face.measure(text) <= width:
        return text
    left, right = 0, len(text)
    while left < right:
        mid = (left + right + 1) // 2
        if face.measure(text[:mid // 2] + "…" + text[len(text) - (mid + 1) // 2:]) <= width:
            left = mid
        else:
            right = mid - 1
    return text[:left // 2] + "…" + text[len(text) - (left + 1) // 2:]


@lru_cache(maxsize=48)
def _mask(size, radius):
    w, h = size
    mask = Image.new("L", (w * 3, h * 3))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 3 - 1, h * 3 - 1), radius * 3, fill=255)
    return mask.resize(size, Image.Resampling.LANCZOS)


def rounded(image, radius):
    image = image.convert("RGBA")
    image.putalpha(_mask(image.size, radius))
    return image


# Small vector drawings on a 24-unit grid, supersampled for smooth edges in Tk.
@lru_cache(maxsize=96)
def glyph(name, size, color):
    scale = 5
    k = size * scale / 24
    image = Image.new("RGBA", (size * scale,) * 2)
    draw = ImageDraw.Draw(image)
    stroke = round(k * 2)

    def line(*points, ink=color):
        points = [(round(x*k), round(y*k)) for x, y in points]
        draw.line(points, fill=ink, width=stroke, joint="curve")
        r = (stroke - 1) / 2
        for x, y in points:
            draw.ellipse((x-r, y-r, x+r, y+r), fill=ink)

    def box(x, y, w, h, radius, fill=None, ink=color):
        draw.rounded_rectangle((x*k, y*k, (x+w)*k, (y+h)*k), radius*k,
                               fill=fill, outline=ink, width=stroke)

    if name == "logo":
        box(0.5, 0.5, 19, 19, 5, "#a9bfff", None)
        box(3, 3, 21, 21, 5, WHITE, None)
        box(4.5, 4.5, 19, 19, 4.5, BLUE, None)
        box(8, 8, 3.3, 3.3, 1.7, WHITE, None)
        line((8, 18), (11.4, 14.5), (13.5, 16.4), (17.7, 12.2), (20, 14.5), ink=WHITE)
    elif name == "folder":
        line((2, 18), (2, 6), (3.5, 4.5), (9, 4.5), (11.5, 7), (20, 7),
             (21.5, 8.5), (21.5, 18), (20, 19.5), (3.5, 19.5), (2, 18))
        line((2, 10.5), (21, 10.5))
    elif name == "lock":
        box(4, 10, 16, 12, 3)
        draw.arc((7*k, 2*k, 17*k, 13*k), 180, 360, fill=color, width=stroke)
        line((7.9, 7), (7.9, 10))
        line((16.1, 7), (16.1, 10))
        line((12, 15), (12, 17))
    elif name == "help":
        box(1, 1, 22, 22, 11)
        draw.arc((8*k, 6*k, 16*k, 13*k), 190, 440, fill=color, width=stroke)
        line((13, 12), (12, 13), (12, 14))
        line((12, 17), (12, 17.2))
    elif name == "settings":
        for y, x in [(7, 15), (17, 9)]:
            line((2, y), (x-3, y))
            line((x+3, y), (22, y))
            box(x-3.5, y-3.5, 7, 7, 3.5)
    elif name == "check":
        line((4, 12), (9.5, 17.5), (20, 6.5))
    elif name == "up":
        line((4, 12), (12, 4), (20, 12))
        line((12, 4), (12, 20))
    elif name in ("arrow", "back"):
        x = 20 if name == "arrow" else 4
        line((12, 4), (x, 12), (12, 20))
        line((4, 12), (20, 12))
    elif name == "close":
        line((5, 5), (19, 19))
        line((19, 5), (5, 19))
    elif name in ("minus", "plus"):
        line((5, 12), (19, 12))
        if name == "plus":
            line((12, 5), (12, 19))
    elif name == "copy":
        line((12, 3), (12, 15))
        line((7, 10), (12, 15), (17, 10))
        line((3, 15), (3, 19), (5, 21), (19, 21), (21, 19), (21, 15))
    elif name == "undo":
        line((8, 4), (3, 9), (8, 14))
        line((3, 9), (15, 9))
        draw.arc((9*k, 8*k, 22*k, 21*k), -90, 90, fill=color, width=stroke)
        line((15, 20), (10, 20))
    elif name == "paw":
        for x, y in ((4, 10), (9, 5), (15, 5), (20, 10)):
            box(x-2, y-2.6, 4, 5.2, 2, color)
        draw.polygon([(x*k, y*k) for x, y in ((5, 18), (10, 11), (14, 11), (19, 18),
                                               (17, 21), (12, 19), (7, 21))], fill=color)
        for x in (8, 16):
            box(x-3, 15, 6, 6, 3, color)
    elif name == "monument":
        line((2, 8), (12, 3), (22, 8), (2, 8))
        for x in (5, 12, 19):
            line((x, 11), (x, 17))
        line((2, 20), (22, 20))
    elif name == "mountains":
        line((2, 20), (9, 7), (16, 20), (2, 20))
        line((13, 14), (17, 10), (22, 20), (16, 20))
        box(14, 2, 6, 6, 3)
    elif name == "screen":
        box(2, 3, 20, 15, 3)
        line((12, 18), (12, 21))
        line((8, 21), (16, 21))
    elif name == "layers":
        box(7, 2, 15, 15, 3)
        line((4, 7), (2, 9), (2, 20), (4, 22), (15, 22), (17, 20))
    elif name == "dots":
        for x in (5, 12, 19):
            box(x-2, 10, 4, 4, 2, color)
    elif name == "people":
        box(5, 3, 9, 9, 4.5)
        draw.arc((1*k, 14*k, 18*k, 27*k), 180, 360, fill=color, width=stroke)
        draw.arc((11*k, 3*k, 20*k, 12*k), -70, 70, fill=color, width=stroke)
        draw.arc((6*k, 14*k, 23*k, 27*k), -62, 0, fill=color, width=stroke)
    elif name == "search":
        box(2, 2, 16, 16, 8)
        line((15.5, 15.5), (21, 21))
    elif name == "chevron":
        line((9, 5), (16, 12), (9, 19))
    elif name == "clock":
        box(1.5, 1.5, 21, 21, 10.5)
        line((12, 6), (12, 12), (16, 14))
    elif name == "calendar":
        box(2, 4, 20, 18, 3)
        line((3, 10), (21, 10))
        for x in (7, 17):
            line((x, 2), (x, 6))
        for x in (7, 12, 17):
            line((x, 15), (x, 15.2))
    elif name in ("grid", "compact"):
        n = 2 if name == "grid" else 3
        step = 21 / n
        for i in range(n):
            for j in range(n):
                box(2 + i*step, 2 + j*step, step-2, step-2, 1.5, color if n == 3 else None)
    elif name == "rescan":
        draw.arc((2*k, 2*k, 22*k, 22*k), 14, 315, fill=color, width=stroke)
        line((18.3, 5.6), (21, 8.3))
        line((15, 8.3), (21, 8.3), (21, 2.3))
    else:
        raise ValueError(f"Unknown icon: {name}")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def icon(name, size=18, color=INK):
    return ImageTk.PhotoImage(glyph(name, size, color))


class Button(tk.Canvas):
    """A pill button with keyboard activation, disabled and focus states."""

    COLORS = {
        "primary": (BLUE, "#2047d6", WHITE),
        "secondary": (PANEL, "#e5ebf5", INK),
        "ghost": (WHITE, PANEL, INK),
        "danger": ("#bf3752", "#a72c44", WHITE),
        "link": (WHITE, SOFT, BLUE),
        "selected": (WHITE, CARD_COLORS["Selected"][1], CARD_COLORS["Selected"][0]),
    }

    def __init__(self, parent, text, command, *, kind="secondary", icon=None, height=40,
                 size=14, pad=None, **kwargs):
        super().__init__(parent, height=height, bd=0, highlightthickness=0, bg=parent["bg"],
                         takefocus=True, cursor="hand2", **kwargs)
        self.height, self.pad = height, pad if pad is not None else round(height * .47)
        self.face = font.Font(self, font=ui_font(size, True))
        self.text, self.kind, self.icon, self.command = text, kind, icon, command
        self.hover = self.pressed = self.focused = False
        self.bind("<Enter>", lambda e: self._set("hover", True))
        self.bind("<Leave>", lambda e: self._set("hover", False))
        self.bind("<FocusIn>", lambda e: self._set("focused", True))
        self.bind("<FocusOut>", lambda e: self._set("focused", False))
        self.bind("<ButtonPress-1>", lambda e: self._set("pressed", True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<space>", self.invoke)
        self.bind("<Return>", self.invoke)
        self._measure()

    def _set(self, name, value):
        setattr(self, name, value)
        self._paint()

    def _measure(self):
        self.icon_size = round(self.height * .45)
        self.content = self.face.measure(self.text) + (self.icon_size if self.icon else 0)
        if self.icon and self.text:
            self.content += 9
        self.width = self.content + 2*self.pad if self.text else self.height
        super().configure(width=self.width)
        self._paint()

    def configure(self, cnf=None, **kwargs):
        if cnf is not None or not kwargs:
            return super().configure(cnf, **kwargs)
        changes = {key: kwargs.pop(key) for key in ("text", "icon", "kind", "command") if key in kwargs}
        if "state" in kwargs:
            enabled = kwargs["state"] != "disabled"
            kwargs.update(takefocus=enabled, cursor="hand2" if enabled else "")
            if not enabled:
                self.pressed = self.hover = False
        if kwargs:
            super().configure(**kwargs)
        for key, value in changes.items():
            setattr(self, key, value)
        self._measure()

    def _paint(self):
        fill, hover, ink = self.COLORS[self.kind]
        if self["state"] == "disabled":
            fill, ink = (WHITE if self.kind == "ghost" else PANEL), "#8995aa"
        elif self.hover:
            fill = hover
        w, h = self.width, self.height
        pill = rounded(Image.new("RGB", (w, h), fill), h//2)
        if self.focused:
            ImageDraw.Draw(pill).rounded_rectangle((2, 2, w-3, h-3), h//2-2,
                                                   outline=ink if ink == WHITE else BLUE, width=2)
        x = (w-self.content)//2
        y = h//2 + int(self.hover and self.pressed)
        if self.icon:
            pill.alpha_composite(glyph(self.icon, self.icon_size, ink), (x, y-self.icon_size//2))
            x += self.icon_size + 9
        self.delete("all")
        self.bg_image = ImageTk.PhotoImage(pill, master=self)
        self.create_image(0, 0, image=self.bg_image, anchor="nw")
        if self.text:
            self.create_text(x, y-1, text=self.text, anchor="w", fill=ink, font=self.face)

    def _release(self, event):
        if self.pressed:
            self._set("pressed", False)
            if 0 <= event.x < self.width and 0 <= event.y < self.height:
                self.invoke()

    def invoke(self, event=None):
        if self["state"] != "disabled":
            self.command()
        return "break"
