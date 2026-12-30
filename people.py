"""Local face grouping for a single review of the current selection."""
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import font, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from theme import BLUE, INK, LINE, MUTED, SOFT, WHITE, Button, rounded, ui_font


MODELS = Path(__file__).resolve().parent / "face_models"


@dataclass
class Group:
    portrait: Image.Image
    paths: set[Path]


def find_people(paths, cancel, events):
    import cv2
    import numpy as np

    if not all((MODELS / name).is_file() for name in ("yunet.onnx", "sface.onnx")):
        raise RuntimeError("Run python setup_faces.py to install the local face models.")
    detector = cv2.FaceDetectorYN.create(str(MODELS / "yunet.onnx"), "", (320, 320), 0.8)
    recognizer = cv2.FaceRecognizerSF.create(str(MODELS / "sface.onnx"), "")
    groups, centers, previews = [], [], {}
    skipped = 0
    for number, path in enumerate(paths, 1):
        if cancel.is_set():
            break
        events.put(f"Finding faces in selected photos… {number:,} of {len(paths):,}")
        try:
            with Image.open(path) as source:
                source.draft("RGB", (1200, 1200))
                image = ImageOps.exif_transpose(source)
                image.thumbnail((1200, 1200))
                image = image.convert("RGB")
            frame = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
            detector.setInputSize(image.size)
            _, faces = detector.detect(frame)
            if faces is None:
                continue
            for face in faces:
                if cancel.is_set():
                    break
                crop = recognizer.alignCrop(frame, face)
                vector = recognizer.feature(crop).flatten()
                vector /= max(np.linalg.norm(vector), 1e-8)
                # Prefer splitting uncertain matches over removing an unrelated photo.
                scores = np.asarray(centers) @ vector if centers else []
                best = int(np.argmax(scores)) if centers else None
                if best is not None and scores[best] >= 0.45 and path not in groups[best].paths:
                    group = groups[best]
                    center = centers[best] * len(group.paths) + vector
                    centers[best] = center / np.linalg.norm(center)
                    group.paths.add(path)
                else:
                    portrait = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
                    groups.append(Group(portrait, {path}))
                    centers.append(vector)
                if path not in previews:
                    image.thumbnail((150, 100))
                    previews[path] = image
        except (OSError, ValueError, Image.DecompressionBombError, cv2.error):
            skipped += 1
    groups.sort(key=lambda group: -len(group.paths))
    return groups, previews, skipped


class _ReviewGrid(tk.Canvas):
    """Keep Tk images only for the visible rows, even in a large selection."""

    CELL = 178
    ROW = 158

    def __init__(self, parent, changed):
        super().__init__(parent, bg=WHITE, highlightthickness=0, takefocus=True)
        self.changed = changed
        self.items = []
        self.thumbs = {}
        self.columns = 1
        self.active = 0
        self.caption = font.Font(self, font=ui_font(13, True))
        self.cards = [self._card(False), self._card(True)]
        self.bind("<Configure>", self.layout)
        self.bind("<Button-1>", self.click)
        self.bind("<Motion>", self.hover)
        self.bind("<FocusIn>", self.draw)
        self.bind("<FocusOut>", self.draw)
        self.bind("<KeyPress>", self.key)

    def _card(self, checked):
        # Render the two shared backgrounds at 3x for smooth edges.
        image = Image.new("RGB", (504, 444), WHITE)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((1, 1, 502, 442), 48, fill=SOFT if checked else WHITE,
                               outline=BLUE if checked else LINE, width=6 if checked else 3)
        draw.ellipse((414, 24, 478, 88), fill=BLUE if checked else WHITE,
                     outline=BLUE if checked else MUTED, width=4)
        if checked:
            draw.line([(430, 55), (442, 67), (463, 44)], fill=WHITE, width=7, joint="curve")
        return ImageTk.PhotoImage(image.resize((168, 148), Image.Resampling.LANCZOS), master=self)

    def show(self, items, checked, faces):
        self.items, self.checked, self.faces = items, checked, faces
        self.active = 0
        self.thumbs.clear()
        self.yview_moveto(0)
        self.layout()
        self.focus_set()
        self.changed()

    def layout(self, event=None):
        width = self.winfo_width()
        self.columns = max(1, width // self.CELL)
        rows = (len(self.items) + self.columns - 1) // self.columns
        self.configure(scrollregion=(0, 0, width, rows * self.ROW))
        self.draw()

    def draw(self, event=None):
        self.delete("all")
        top = max(0, int(self.canvasy(0)))
        start = top // self.ROW * self.columns
        end = min(len(self.items), ((top + self.winfo_height() - 1) // self.ROW + 1) * self.columns)
        if not start <= self.active < end:
            self.active = min(start + (self.columns if top % self.ROW else 0), end - 1)
        self.thumbs = {i: thumb for i, thumb in self.thumbs.items() if start <= i < end}
        for i in range(start, end):
            key, image, caption = self.items[i]
            row, col = divmod(i, self.columns)
            x = round((col + 0.5) * self.winfo_width() / self.columns)
            y = row * self.ROW + self.ROW // 2
            checked = key in self.checked
            if i not in self.thumbs:
                # Show the entire shot when checking group photos.
                thumb = ImageOps.contain(image, (102, 102) if self.faces else (146, 86))
                thumb = rounded(thumb, 51 if self.faces else 8)
                self.thumbs[i] = ImageTk.PhotoImage(thumb, master=self)
            tags = (f"tile{i}",)
            self.create_image(x, y, image=self.cards[checked], tags=tags)
            self.create_image(x, y - (12 if self.faces else 0), image=self.thumbs[i], tags=tags)
            if self.caption.measure(caption) > 148:
                n = min(10, (len(caption) - 1) // 2)
                while n > 1 and self.caption.measure(caption[:n] + "…" + caption[-n:]) > 148:
                    n -= 1
                caption = caption[:n] + "…" + caption[-n:]
            self.create_text(x, y + 55, text=caption, font=self.caption,
                             fill=BLUE if checked else INK, tags=tags)
            if i == self.active and self.focus_get() == self:
                self.create_line(x - 15, y + 67, x + 15, y + 67, width=3, fill=BLUE,
                                 capstyle="round", tags=tags)

    def hover(self, event):
        cursor = "hand2" if self.gettags("current") else ""
        if self.cget("cursor") != cursor:
            self.configure(cursor=cursor)

    def click(self, event):
        tags = self.gettags("current")
        if tags:
            self.focus_set()
            self.active = int(tags[0][4:])
            self.toggle()

    def toggle(self):
        key = self.items[self.active][0]
        self.checked.symmetric_difference_update({key})
        self.changed()
        self.draw()

    def key(self, event):
        if not self.items:
            return
        if event.keysym in ("space", "Return"):
            self.toggle()
            return "break"
        offsets = {"Left": -1, "Right": 1, "Up": -self.columns, "Down": self.columns,
                   "Home": -len(self.items), "End": len(self.items)}
        if event.keysym not in offsets:
            return
        self.active = min(len(self.items) - 1, max(0, self.active + offsets[event.keysym]))
        y = self.active // self.columns * self.ROW
        top = self.canvasy(0)
        if y < top or y + self.ROW > top + self.winfo_height():
            rows = (len(self.items) + self.columns - 1) // self.columns
            self.yview_moveto(y / (rows * self.ROW))
        self.draw()
        return "break"


def review_people(parent, groups, previews, skipped, apply):
    dialog = tk.Toplevel(parent, bg=WHITE)
    dialog.title("Exclude People")
    dialog.transient(parent)
    width = min(800, dialog.winfo_screenwidth() - 48)
    height = min(612, dialog.winfo_screenheight() - 96)
    x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    dialog.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
    dialog.minsize(520, 440)
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    dialog.grab_set()
    step = tk.Label(dialog, bg=WHITE, fg=BLUE, font=ui_font(12, True))
    step.pack(anchor="w", padx=28, pady=(22, 4))
    heading = tk.Label(dialog, bg=WHITE, fg=INK, font=ui_font(26, True))
    heading.pack(anchor="w", padx=28)
    hint = tk.Label(dialog, bg=WHITE, fg=MUTED, font=ui_font(14), justify="left", anchor="w")
    hint.pack(fill="x", padx=28, pady=(4, 12))
    hint.bind("<Configure>", lambda e: hint.configure(wraplength=max(1, e.width - 6)))

    chosen, removed = set(), set()

    def matches():
        return set().union(*(groups[i].paths for i in chosen))

    def update():
        if grid.faces:
            count = len(matches())
            review.configure(text=f"Review matches ({count:,})", state="normal" if count else "disabled")
        else:
            remove.configure(text=f"Remove {len(removed):,} from selection",
                             state="normal" if removed else "disabled")

    def show_faces():
        step.configure(text="STEP 1 OF 2")
        heading.configure(text="Choose faces to exclude")
        message = ("You’ll review every match, including group shots. Faces may appear more than "
                   "once, and the app can miss or misidentify people.")
        if skipped:
            message += f" Couldn’t fully check {skipped:,} photo{'s' if skipped != 1 else ''}."
        hint.configure(text=message)
        remove.pack_forget()
        back.pack_forget()
        review.pack(side="right")
        items = [(i, group.portrait, f"{len(group.paths):,} photo{'s' if len(group.paths) != 1 else ''}")
                 for i, group in enumerate(groups)]
        grid.show(items, chosen, faces=True)

    def show_matches():
        step.configure(text="STEP 2 OF 2")
        heading.configure(text="Review matching photos")
        hint.configure(text="Uncheck photos to keep them in your selection. Removing a photo "
                            "here leaves the original in place.")
        review.pack_forget()
        back.pack(side="left", padx=8)
        remove.pack(side="right")
        removed.clear()
        removed.update(matches().intersection(previews))
        items = [(p, image, p.name) for p, image in previews.items() if p in removed]
        grid.show(items, removed, faces=False)

    def confirm():
        if removed:
            dialog.destroy()
            apply(removed)

    actions = tk.Frame(dialog, bg=WHITE)
    actions.pack(side="bottom", fill="x", padx=24, pady=16)
    tk.Frame(dialog, bg=LINE, height=1).pack(side="bottom", fill="x")
    Button(actions, "Cancel", dialog.destroy, kind="ghost").pack(side="left")
    back = Button(actions, "Back", show_faces, icon="back")
    review = Button(actions, "Review matches", show_matches, kind="primary")
    remove = Button(actions, "Remove from selection", confirm, kind="danger")
    def on_scroll(start, end):
        bar.set(start, end)
        if float(start) > 0 or float(end) < 1:
            bar.place(relx=1, anchor="ne", relheight=1)
        else:
            bar.place_forget()
        grid.draw()

    body = tk.Frame(dialog, bg=WHITE)
    body.pack(fill="both", expand=True, pady=(0, 12))
    grid = _ReviewGrid(body, update)
    bar = ttk.Scrollbar(body, command=grid.yview)
    grid.configure(yscrollcommand=on_scroll)
    grid.pack(fill="both", expand=True, padx=24)
    dialog.bind("<MouseWheel>", lambda e: grid.yview_scroll(-1 if e.delta > 0 else 1, "units"))
    dialog.bind("<Button-4>", lambda e: grid.yview_scroll(-1, "units"))
    dialog.bind("<Button-5>", lambda e: grid.yview_scroll(1, "units"))
    show_faces()
