"""Local face grouping for a single review of the current selection."""
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageOps, ImageTk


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


def review_people(parent, groups, previews, skipped, apply):
    dialog = tk.Toplevel(parent)
    dialog.title("Exclude People")
    dialog.transient(parent)
    dialog.geometry("720x580")
    dialog.minsize(520, 380)
    dialog.bind("<Escape>", lambda e: dialog.destroy())
    dialog.grab_set()
    heading = ttk.Label(dialog, font="TkHeadingFont")
    heading.pack(anchor="w", padx=16, pady=(14, 4))
    hint = ttk.Label(dialog, wraplength=480)
    hint.pack(anchor="w", padx=16, pady=(0, 8))
    actions = ttk.Frame(dialog, padding=12)
    actions.pack(side="bottom", fill="x")
    ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="left")
    proceed = ttk.Button(actions)
    proceed.pack(side="right")
    back = ttk.Button(actions, text="Back", command=lambda: show(False))
    canvas = tk.Canvas(dialog, highlightthickness=0)
    bar = ttk.Scrollbar(dialog, command=canvas.yview)
    bar.pack(side="right", fill="y")
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(fill="both", expand=True)
    grid = ttk.Frame(canvas)
    item = canvas.create_window(0, 0, window=grid, anchor="nw")
    grid.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    dialog.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
    dialog.bind("<Button-4>", lambda e: canvas.yview_scroll(-1, "units"))
    dialog.bind("<Button-5>", lambda e: canvas.yview_scroll(1, "units"))

    def resize(event=None):
        width = max(1, canvas.winfo_width())
        canvas.itemconfigure(item, width=width)
        columns = max(1, width // 195)
        for i, button in enumerate(grid.winfo_children()):
            button.grid(row=i // columns, column=i % columns, padx=6, pady=6)

    canvas.bind("<Configure>", resize)
    chosen = [tk.BooleanVar(dialog) for _ in groups]
    removed = {}

    def matches():
        return set().union(*(g.paths for g, flag in zip(groups, chosen) if flag.get()))

    def update():
        count = sum(flag.get() for flag in removed.values()) if removed else len(matches())
        text = f"Remove {count} from selection" if removed else f"Review matches ({count})"
        proceed.configure(text=text, state="normal" if count else "disabled")

    def advance():
        if not removed:
            show(True)
            return
        paths = {path for path, flag in removed.items() if flag.get()}
        dialog.destroy()
        apply(paths)

    def show(review):
        for child in grid.winfo_children():
            child.destroy()
        removed.clear()
        if review:
            heading.configure(text="Check the photos to remove")
            hint.configure(text="Uncheck any photo you want to keep. Originals will stay in place.")
            back.pack(side="left", padx=8)
            paths = matches()
            removed.update((p, tk.BooleanVar(dialog, True)) for p in previews if p in paths)
            tiles = [(previews[p], p.name, flag) for p, flag in removed.items()]
        else:
            back.pack_forget()
            heading.configure(text="Choose faces to exclude from Selected")
            hint.configure(text="The same person may appear more than once. Matches can be wrong "
                           "or missed. Group photos count too." +
                           (f" Could not fully check {skipped} photos." if skipped else ""))
            tiles = [(g.portrait, f"{len(g.paths)} photo" + ("s" if len(g.paths) != 1 else ""), flag)
                     for g, flag in zip(groups, chosen)]
        for image, text, flag in tiles:
            thumb = ImageTk.PhotoImage(image, master=dialog)
            button = tk.Checkbutton(grid, image=thumb, compound="top", text=text,
                                    wraplength=140, variable=flag, command=update)
            button.image = thumb
        resize()
        canvas.yview_moveto(0)
        update()

    proceed.configure(command=advance)
    show(False)
