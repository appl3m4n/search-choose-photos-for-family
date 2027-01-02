"""A virtualized masonry grid. Only visible photos and a small buffer are decoded."""
import sys
import tkinter as tk
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from tkinter import font, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from theme import BLUE, CARD_COLORS, EMERALD, INK, MUTED, PANEL, WHITE, clipped, glyph, rounded, ui_font


def _thumbnail(path, width, height):
    with Image.open(path) as source:
        source.draft("RGB", (max(width, height),) * 2)
        original = ImageOps.exif_transpose(source)
        tile = ImageOps.fit(original.convert("RGB"), (width, height), Image.Resampling.LANCZOS)
        return rounded(tile, 13)


def _badge(name, color, background):
    image = rounded(Image.new("RGB", (30, 30), WHITE), 15)
    center = rounded(Image.new("RGB", (26, 26), background), 13)
    image.alpha_composite(center, (2, 2))
    image.alpha_composite(glyph(name, 18, color), (6, 6))
    return ImageTk.PhotoImage(image)


class PhotoGrid(tk.Canvas):
    GAP = 10

    def __init__(self, parent, gallery):
        super().__init__(parent, bg=WHITE, highlightthickness=0, takefocus=True)
        self.gallery = gallery
        self.compact = False
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = self.poll_timer = self.resize_timer = None
        self.images = {}
        self.chips = {}
        self.badges = {"remove": _badge("check", WHITE, EMERALD),
                       "select": _badge("plus", BLUE, WHITE),
                       "exclude": _badge("close", "#ac3046", WHITE)}
        self.face = font.Font(self, font=ui_font(13, True))
        self.tiles = []
        self.rows = []
        self.indices = []
        self.active = 0
        self.hover = None
        self.ring_size = None
        self.height = 1
        self.scroll_range = None
        # Native Windows tracks ignore troughcolor. Replace only the track.
        style = ttk.Style(parent)
        track = "Gallery.Vertical.Scrollbar.trough"
        if track not in style.element_names():
            image = tk.PhotoImage(master=parent, width=1, height=1)
            image.put(WHITE, to=(0, 0, 1, 1))
            parent.winfo_toplevel().gallery_track = image
            style.element_create(track, "image", image, border=0, sticky="nswe")
            _, options = style.layout("Vertical.TScrollbar")[0]
            style.layout("Gallery.Vertical.TScrollbar", [(track, options)])
        self.bar = ttk.Scrollbar(parent, orient="vertical", command=self.yview,
                                 style="Gallery.Vertical.TScrollbar")
        self.configure(yscrollcommand=self.on_scroll)
        self.pack(fill="both", expand=True, padx=32)
        self.bind("<Configure>", self.resize)
        self.bind("<Button-1>", self.click)
        self.bind("<Motion>", self.motion)
        self.bind("<Leave>", self.leave)
        self.bind("<KeyPress>", self.key)
        self.bind("<FocusIn>", self.focus_ring)
        self.bind("<FocusOut>", self.focus_ring)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            gallery.window.bind(event, self.wheel)

    def resize(self, event):
        if self.resize_timer:
            self.after_cancel(self.resize_timer)
        self.resize_timer = self.after(65, self.layout)

    def layout(self, reset=False):
        if self.resize_timer:
            self.after_cancel(self.resize_timer)
            self.resize_timer = None
        width = self.winfo_width()
        if width < 100:
            return
        anchor = 0 if reset else next((i for i in self.indices if self.tiles[i][1] >= self.canvasy(0)), 0)
        columns = max(1, (width + self.GAP) // (166 if self.compact else 220))
        resize = columns != len(self.rows)
        self.rows = [[] for _ in range(columns)]
        self.tiles = []
        self.slot = (width + self.GAP) / columns
        heights = [0] * columns
        for i, photo in enumerate(self.gallery.visible):
            col = heights.index(min(heights))
            x, y = round(col*self.slot), heights[col]
            w = round((col+1)*self.slot) - x - self.GAP
            h = round(w / max(.76, min(1.48, photo.aspect)))
            self.tiles.append((x, y, w, h))
            self.rows[col].append((y, i))
            heights[col] += h + self.GAP
        self.height = max(1, max(heights))
        self.configure(scrollregion=(0, 0, width, self.height))
        if reset:
            self.active = 0
            self.yview_moveto(0)
        elif resize and anchor < len(self.tiles):
            self.yview_moveto(self.tiles[anchor][1] / self.height)
        self.active = min(self.active, max(0, len(self.tiles)-1))
        self.draw()

    def on_scroll(self, start, end):
        if self.scroll_range == (start, end):
            return
        self.scroll_range = start, end
        self.bar.set(start, end)
        if float(start) > 0 or float(end) < 1:
            self.bar.place(relx=1, anchor="ne", relheight=1)
        else:
            self.bar.place_forget()
        self.draw()
        if self.tiles and self.indices:
            top = self.canvasy(0)
            bottom = top + self.winfo_height()
            _, y, _, h = self.tiles[self.active]
            if y+h <= top or y >= bottom:
                self.active = min(self.indices, key=lambda i: abs(self.tiles[i][1]-top))
                self.focus_ring()

    def wheel(self, event):
        if not self.winfo_ismapped() or self.gallery.window.grab_current():
            return
        if event.num in (4, 5):
            pixels = -80 if event.num == 4 else 80
        else:
            pixels = -event.delta * (4 if sys.platform == "darwin" else .85)
        self.yview_moveto((self.canvasy(0) + pixels) / self.height)

    def draw(self):
        top = max(0, self.canvasy(0) - 100)
        bottom = top + self.winfo_height() + 240
        self.indices = []
        for lane in self.rows:
            start = max(0, bisect_right(lane, (top, len(self.tiles))) - 1)
            stop = bisect_right(lane, (bottom, len(self.tiles)))
            self.indices.extend(i for y, i in lane[start:stop])
        self.indices.sort()
        self.images = {key: self.images[key] for i in self.indices
                       if (key := self.key_for(i)) in self.images}
        self.delete("all")
        self.hover = None
        if not self.tiles:
            if self.gallery.search.get().strip():
                message = "No matches. Try another filename or subject."
            elif self.gallery.category != "All categories":
                message = "No matches in this category. Try All categories or another tab."
            else:
                message = {"Selected": "Select photos in All photos to see them here.",
                           "Needs Review": "You’re all caught up. No photos left to review.",
                           "Excluded": "No excluded photos.",
                           "All Photos": "No photos found. Try a different folder or include subfolders."}[self.gallery.view.get()]
            self.create_text(self.winfo_width()//2, self.winfo_height()//2, text=message,
                             font=ui_font(17), fill=MUTED)
        for i in self.indices:
            self.draw_tile(i)
        self.focus_ring()
        if self.pending is None:
            self.load()

    def key_for(self, index):
        return (self.gallery.visible[index].path, *self.tiles[index][2:])

    def backdrop_image(self):
        # Reuse the viewport cache, including partially visible first and last rows.
        layer = Image.new("RGB", (max(1, self.winfo_width()//5), max(1, self.winfo_height()//5)), WHITE)
        top = int(self.canvasy(0))
        for i in self.indices:
            x, y, w, h = self.tiles[i]
            image = self.images.get(self.key_for(i))
            if image and y+h > top and y < top+self.winfo_height():
                tile = ImageTk.getimage(image).reduce(5)
                layer.paste(tile, (x//5, (y-top)//5), tile)
        return layer

    def clear_cache(self):
        if self.poll_timer:
            self.after_cancel(self.poll_timer)
        if self.pending:
            self.pending[0].cancel()
        self.poll_timer = self.pending = None
        self.images.clear()

    def draw_tile(self, index):
        photo = self.gallery.visible[index]
        x, y, w, h = self.tiles[index]
        tag = f"tile{index}"
        self.delete(tag)
        key = self.key_for(index)
        image = self.images.get(key)
        if image:
            self.create_image(x, y, image=image, anchor="nw", tags=tag)
        else:
            self.create_rectangle(x, y, x+w, y+h, fill=PANEL, outline="", tags=tag)
            if key in self.images:
                self.create_text(x+w//2, y+h//2, text="Preview unavailable", fill=MUTED,
                                 font=ui_font(14), tags=tag)
        state = self.gallery.photo_state(photo)
        if photo.readable:
            action = "remove" if state == "Selected" else "select"
            self.create_image(x+w-25, y+25, image=self.badges[action], tags=tag)
            if state == "Needs Review":
                self.create_image(x+w-62, y+25, image=self.badges["exclude"], tags=tag)
        if state != "Selected":
            label = ("Needs review" if state == "Needs Review" else state) if photo.readable else "Unreadable"
            color, tint = CARD_COLORS[state]
            self.chip(x+10, y+h-37, label, color, tint, (tag, f"state{index}"))
        if self.hover and self.hover[0] == index:
            self.draw_hint()
        self.tag_raise("focus")

    def chip(self, x, y, text, ink, tint, tag):
        width = self.face.measure(text) + 22
        key = (width, tint)
        if key not in self.chips:
            self.chips[key] = ImageTk.PhotoImage(rounded(Image.new("RGB", (width, 27), tint), 13), master=self)
        self.create_image(x, y, image=self.chips[key], anchor="nw", tags=tag)
        self.create_text(x+11, y+13, text=text, fill=ink, font=self.face, anchor="w", tags=tag)

    def load(self):
        # Keep a single decode in flight so fast scrolling skips obsolete work.
        self.poll_timer = None
        if self.pending:
            future, key = self.pending
            if future.done():
                self.pending = None
                index = next((i for i in self.indices if self.key_for(i) == key), None)
                if index is not None:
                    try:
                        self.images[key] = ImageTk.PhotoImage(future.result(), master=self)
                    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                        self.images[key] = None
                    self.draw_tile(index)
        if not self.pending:
            for i in self.indices:
                key = self.key_for(i)
                if key not in self.images:
                    self.pending = self.worker.submit(_thumbnail, *key), key
                    break
        if self.pending:
            self.poll_timer = self.after(12, self.load)

    def hit(self, event):
        if not self.tiles:
            return None
        x, y = event.x, self.canvasy(event.y)
        col = int(x // self.slot)
        if not 0 <= col < len(self.rows):
            return None
        lane = self.rows[col]
        row = bisect_right(lane, (y, len(self.tiles))) - 1
        if row < 0:
            return None
        index = lane[row][1]
        left, top, w, h = self.tiles[index]
        if x >= left+w or y >= top+h:
            return None
        photo = self.gallery.visible[index]
        if photo.readable and y-top < 44:
            state = self.gallery.photo_state(photo)
            if x >= left+w-44:
                return index, "Remove" if state == "Selected" else "Select"
            if state == "Needs Review" and x >= left+w-81:
                return index, "Exclude"
        return index, "Preview"

    def motion(self, event):
        hover = self.hit(event)
        if self.hover != hover:
            self.hover = hover
            cursor = "hand2" if hover else ""
            if self["cursor"] != cursor:
                self.configure(cursor=cursor)
            self.draw_hint()

    def leave(self, event):
        self.hover = None
        self.draw_hint()

    def draw_hint(self):
        self.delete("hint")
        if hasattr(self, "hidden_state"):
            self.itemconfigure(self.hidden_state, state="normal")
            del self.hidden_state
        if self.hover:
            index, action = self.hover
            x, y, w, h = self.tiles[index]
            if action == "Preview":
                photo = self.gallery.visible[index]
                name = photo.path.name
                if self.gallery.sort_order != "scan":
                    name = photo.date.strftime("%d %b %Y  ·  %H:%M") if photo.date else "Date unknown"
                action = clipped(name, self.face, w-44)
                self.hidden_state = f"state{index}"
                self.itemconfigure(self.hidden_state, state="hidden")
                self.chip(x+10, y+h-37, action, WHITE, INK, "hint")
            else:
                self.chip(x+10, y+10, action, WHITE, INK, "hint")

    def click(self, event):
        hit = self.hit(event)
        if hit:
            self.active, action = hit
            self.focus_set()
            self.focus_ring()
            self.activate(action)

    def activate(self, action):
        photo = self.gallery.visible[self.active]
        if action == "Preview":
            self.gallery.preview(photo)
        else:
            self.gallery.toggle(photo, exclude=action == "Exclude")

    def reveal(self, photo):
        try:
            self.active = self.gallery.visible.index(photo)
        except ValueError:
            return
        self.scroll_to_active()

    def scroll_to_active(self):
        _, y, _, h = self.tiles[self.active]
        top = self.canvasy(0)
        if y < top or y+h > top+self.winfo_height():
            self.yview_moveto(y/self.height)
        self.focus_ring()

    def focus_ring(self, event=None):
        self.delete("focus")
        if self.focus_get() == self and self.active < len(self.tiles):
            x, y, w, h = self.tiles[self.active]
            if self.ring_size != (w, h):
                outline = Image.new("RGBA", (w*2, h*2))
                draw = ImageDraw.Draw(outline)
                draw.rounded_rectangle((1, 1, w*2-2, h*2-2), 26, outline=BLUE, width=6)
                draw.rounded_rectangle((7, 7, w*2-8, h*2-8), 20, outline=WHITE, width=3)
                self.ring = ImageTk.PhotoImage(outline.resize((w, h), Image.Resampling.LANCZOS), master=self)
                self.ring_size = w, h
            self.create_image(x, y, image=self.ring, anchor="nw", tags="focus")

    def key(self, event):
        if not self.tiles:
            return
        key = event.keysym
        if key in ("Return", "space", "x", "X"):
            if key == "Return":
                self.activate("Preview")
            elif key == "space":
                self.activate("Select")
            elif self.gallery.photo_state(self.gallery.visible[self.active]) == "Needs Review":
                self.activate("Exclude")
            return "break"
        if key in ("Prior", "Next"):
            self.yview_scroll(-1 if key == "Prior" else 1, "pages")
            return "break"
        if key in ("Left", "Right", "Up", "Down"):
            x, y, w, h = self.tiles[self.active]
            col = round(x / self.slot)
            if key in ("Up", "Down"):
                lane = self.rows[col]
                row = bisect_right(lane, (y, self.active))-1
                row += -1 if key == "Up" else 1
                if 0 <= row < len(lane):
                    self.active = lane[row][1]
            else:
                col += -1 if key == "Left" else 1
                if 0 <= col < len(self.rows) and self.rows[col]:
                    lane = self.rows[col]
                    pos = bisect_right(lane, (y+h/2, len(self.tiles)))
                    self.active = lane[max(0, pos-1)][1]
        elif key in ("Home", "End"):
            self.active = 0 if key == "Home" else len(self.tiles)-1
        else:
            return
        self.scroll_to_active()
        return "break"

    def destroy(self):
        for timer in (self.poll_timer, self.resize_timer):
            if timer:
                self.after_cancel(timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()
