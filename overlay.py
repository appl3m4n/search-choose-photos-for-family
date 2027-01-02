"""Modal surfaces inside the main Tk window, with a local frosted backdrop."""
import tkinter as tk
from functools import lru_cache
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

from theme import INK, MUTED, PANEL, WHITE, Button, ui_font


@lru_cache(maxsize=32)
def _type(size):
    try:
        return ImageFont.truetype("segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default()


def _frost(window):
    """Composite at 1/5 resolution from the app's own visible artwork and controls.

    No screen capture or file reads. This also works when another window overlaps
    the app or the desktop is scaled across multiple monitors.
    """
    base = Image.new("RGB", (max(1, window.winfo_width()//5), max(1, window.winfo_height()//5)), WHITE)
    draw = ImageDraw.Draw(base)
    left, top = window.winfo_rootx(), window.winfo_rooty()

    def paint(widget):
        if not widget.winfo_ismapped():
            return
        x, y = (widget.winfo_rootx()-left)//5, (widget.winfo_rooty()-top)//5
        w, h = widget.winfo_width()//5, widget.winfo_height()//5
        if hasattr(widget, "backdrop_image") and w and h:
            image = widget.backdrop_image()
            if image is not None:
                base.paste(image.resize((w, h), Image.Resampling.BILINEAR), (x, y))
        elif isinstance(widget, Button):
            color, _, ink = widget.COLORS[widget.kind]
            draw.rounded_rectangle((x, y, x+w, y+h), h//2, fill=color)
            draw.text((x+w//2, y+h//2), widget.text, fill=ink, font=_type(3), anchor="mm")
        elif isinstance(widget, tk.Label) and widget["text"] and w and h:
            size = max(3, int(widget.tk.call("font", "metrics", widget["font"], "-linespace"))//6)
            # Clip wrapped labels to their bounds in the low-resolution composite.
            label = Image.new("RGB", (w, h), WHITE)
            ImageDraw.Draw(label).text((0, h//2), widget["text"], font=_type(size),
                                       fill=widget["fg"], anchor="lm", stroke_width=int(size > 7))
            base.paste(label, (x, y))
        for child in widget.winfo_children():
            paint(child)

    paint(window)
    base = base.filter(ImageFilter.GaussianBlur(2.6))
    base = Image.blend(base, Image.new("RGB", base.size, "#e4ecff"), .28)
    return Image.blend(base, Image.new("RGB", base.size, INK), .16)


@lru_cache(maxsize=8)
def _corners(radius):
    """Antialias just the curved edges, even when resizing a large preview."""
    diameter = 2 * radius * 8
    mask = Image.new("L", (diameter, diameter))
    ImageDraw.Draw(mask).ellipse((0, 0, diameter - 1, diameter - 1), fill=255)
    corner = mask.resize((2 * radius, 2 * radius), Image.Resampling.BOX).crop((0, 0, radius, radius))
    return (corner, corner.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
            corner.transpose(Image.Transpose.FLIP_TOP_BOTTOM), corner.transpose(Image.Transpose.ROTATE_180))


def _panel_layer(frame, bounds, radius, color):
    left, top, right, bottom = bounds
    radius = min(radius, (right - left) // 2, (bottom - top) // 2)
    frame.paste(color, (left + radius, top, right - radius, bottom))
    frame.paste(color, (left, top + radius, right, bottom - radius))
    origins = ((left, top), (right - radius, top), (left, bottom - radius),
               (right - radius, bottom - radius))
    for (x, y), mask in zip(origins, _corners(radius)):
        frame.paste(color, (x, y, x + radius, y + radius), mask)


class Overlay(tk.Frame):
    """A centered panel with local keyboard navigation and a dismissible scrim."""

    def __init__(self, parent, width, height):
        self.frost = _frost(parent)
        self.previous_focus = parent.focus_get()
        self.dimensions = width, height
        self.backdrop = tk.Label(parent, bg=PANEL, bd=0, padx=0, pady=0)
        super().__init__(parent, bg=WHITE, bd=0)
        self.dismiss = self.destroy
        self.timer = None
        self.backdrop.place(x=0, y=0, relwidth=1, relheight=1)
        self.backdrop.bind("<Configure>", self._size)
        self._size()
        self.lift()
        self.grab_set()
        self.focus_set()
        self.bind("<Button-1>", self._outside)
        self.on_key("<Escape>", lambda e: self.dismiss())
        self.on_key("<Tab>", self._cycle)
        self.on_key("<Shift-Tab>", self._cycle)
        if self.tk.call("tk", "windowingsystem") == "x11":
            self.on_key("<ISO_Left_Tab>", self._cycle)
        self.route_timer = self.after_idle(self._route)

    def _route(self):
        # Replace the root bindtag inside this panel. App shortcuts cannot
        # start a second operation while an overlay is active.
        self.route_timer = None
        root = str(self.master)
        self.bindtags(tuple(tag for tag in self.bindtags() if tag != root))
        pending = self.winfo_children()
        while pending:
            child = pending.pop()
            child.bindtags(tuple(str(self) if tag == root else tag for tag in child.bindtags()))
            pending.extend(child.winfo_children())

    def on_key(self, sequence, action):
        self.bind(sequence, action)

    def _cycle(self, event):
        widget = event.widget
        seen = set()
        while widget not in seen:
            seen.add(widget)
            widget = widget.tk_focusPrev() if event.state & 1 else widget.tk_focusNext()
            if not widget:
                break
            if str(widget).startswith(str(self) + "."):
                widget.focus_set()
                break
        return "break"

    def _outside(self, event):
        x, y = event.x_root-self.winfo_rootx(), event.y_root-self.winfo_rooty()
        if x < -5 or y < -16 or x >= self.winfo_width()+5 or y >= self.winfo_height()+16:
            self.dismiss()

    def _size(self, event=None):
        w, h = self.master.winfo_width(), self.master.winfo_height()
        width = min(self.dimensions[0], max(1, w-80))
        height = min(self.dimensions[1], max(1, h-80))
        x, y = (w-width)//2, (h-height)//2
        self.place(x=x, y=y, width=width, height=height)
        if self.timer:
            self.after_cancel(self.timer)
        self.timer = self.after_idle(self._paint, w, h, x, y, width, height)

    def _paint(self, w, h, x, y, width, height):
        self.timer = None
        # The white rim extends past the rectangular widget so every panel
        # has smooth corners even with native child controls.
        shadow = Image.new("L", self.frost.size)
        ImageDraw.Draw(shadow).rounded_rectangle(
            ((x-6)//5, (y-6)//5, (x+width+6)//5, (y+height+24)//5), 5, fill=70)
        frame = self.frost.copy()
        frame.paste(INK, (0, 0, *frame.size), shadow.filter(ImageFilter.GaussianBlur(4)))
        frame = frame.resize((w, h), Image.Resampling.BILINEAR)
        for inset, color in ((0, WHITE), (2, "#eef3fc"), (4, WHITE)):
            dx, dy = 9 - inset, 20 - inset
            _panel_layer(frame, (x-dx, y-dy, x+width+dx, y+height+dy), 27-inset, color)
        self.backdrop.image = ImageTk.PhotoImage(frame, master=self)
        self.backdrop.configure(image=self.backdrop.image)

    def destroy(self):
        for timer in (self.timer, self.route_timer):
            if timer:
                self.after_cancel(timer)
        self.grab_release()
        super().destroy()
        if self.backdrop.winfo_exists():
            self.backdrop.destroy()
        if self.previous_focus and self.previous_focus.winfo_exists() and self.previous_focus.winfo_viewable():
            self.previous_focus.focus_set()


def prompt(parent, title, message, *, accept="OK", action=None):
    """Present an error or request confirmation without a blocking event loop."""
    long = len(message) > 160 or message.count("\n") > 3
    dialog = Overlay(parent, 500, 320 if long else 220)
    tk.Label(dialog, text=title, font=ui_font(23, True), bg=WHITE, fg=INK).pack(
        anchor="w", padx=24, pady=(10, 4))
    buttons = tk.Frame(dialog, bg=WHITE)
    buttons.pack(side="bottom", fill="x", padx=24, pady=8)

    def confirm():
        dialog.destroy()
        if action:
            action()

    primary = Button(buttons, accept, confirm, kind="primary")
    primary.pack(side="right")
    if action:
        cancel = Button(buttons, "Cancel", dialog.destroy, kind="ghost")
        cancel.pack(side="right", padx=8)
        cancel.focus_set()
    else:
        primary.focus_set()
    if long:
        body = ScrolledText(dialog, bg=WHITE, fg=MUTED, font=ui_font(15), wrap="word", bd=0)
        body.insert("1.0", message)
        body.configure(state="disabled")
        body.pack(fill="both", expand=True, padx=24, pady=6)
    else:
        tk.Label(dialog, text=message, bg=WHITE, fg=MUTED, justify="left",
                 wraplength=444, font=ui_font(15)).pack(anchor="w", padx=24, pady=6)
    return dialog
