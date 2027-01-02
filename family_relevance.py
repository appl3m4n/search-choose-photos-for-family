"""Install a local subject check into the Family Photo Picker starter app."""

from __future__ import annotations

import argparse
import os
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

MODEL_ID = "openai/clip-vit-base-patch32"
# This compares relative model scores. It is not a calibrated probability.
REVIEW_MARGIN = 1.5
REVIEW_REASON = "Needs review. The subject could not be classified confidently."
SHAREABLE = (
    ("people", "a close-up portrait of a smiling man, woman or child"),
    ("people", "a candid photo of a person or a selfie"),
    ("people", "a family photo of parents with children outdoors"),
    ("gathering", "a personal photo of a family gathering, party, or celebration"),
    ("animals", "a photograph of a pet dog or cat"),
    ("animals", "a wildlife photograph of an animal or bird"),
    ("monuments", "a photograph of a famous landmark or monument"),
    ("monuments", "a photograph of a statue, cathedral, castle or historic building"),
    ("outing", "a landscape photograph of mountains, a lake or the sea"),
    ("outing", "an outdoor photograph of nature, flowers or trees"),
    ("outing", "a vacation photo of a town or city skyline"),
    ("outing", "a photograph of a scenic road trip or sailing trip"),
    ("special occasion", "a photo of a birthday cake, holiday meal, or special occasion"),
)
OTHER = (
    ("clothing or everyday object", "a snapshot of a coat, jacket, or other item of clothing by itself"),
    ("everyday object", "a snapshot of an ordinary household object or piece of furniture by itself"),
    ("shopping or product photo", "a product listing or a plain photo of an item for sale"),
    ("screenshots", "a screenshot of a computer or phone screen with app icons, menus, messages or a website"),
    ("documents", "a text document, receipt, or scanned page"),
)
LABELS = SHAREABLE + OTHER


class FamilyRelevance:
    def __init__(self, *, local_only: bool):
        self.face_error = None
        self.clip_error = None
        try:
            self.load_face_detector()
        except Exception as error:
            self.face_error = error
        try:
            self.load_clip(local_only)
        except Exception as error:
            self.clip_error = error

    def load_face_detector(self):
        import cv2
        import numpy as np

        self.cv2 = cv2
        self.np = np
        cascade = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        self.face_detector = cv2.CascadeClassifier(str(cascade))
        if self.face_detector.empty():
            raise RuntimeError(f"OpenCV could not load its face cascade: {cascade}")

    def load_clip(self, local_only):
        if local_only:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import torch
        from transformers import CLIPModel, CLIPProcessor

        self.torch = torch
        self.processor = CLIPProcessor.from_pretrained(MODEL_ID, local_files_only=local_only)
        self.model = CLIPModel.from_pretrained(MODEL_ID, local_files_only=local_only)
        self.model.eval()
        tokens = self.processor(text=[prompt for _, prompt in LABELS], return_tensors="pt", padding=True)
        with torch.inference_mode():
            text = self.model.text_projection(self.model.text_model(**tokens).pooler_output)
            self.text_vectors = torch.nn.functional.normalize(text)

    def clip_scores(self, image):
        inputs = self.processor(images=image, return_tensors="pt")
        with self.torch.inference_mode():
            vision = self.model.vision_model(**inputs).pooler_output
            vector = self.torch.nn.functional.normalize(self.model.visual_projection(vision))
            return ((vector @ self.text_vectors.T) * self.model.logit_scale.exp())[0].tolist()

    def assess(self, image):
        subject = ""
        reason = "Needs review. The CLIP subject model could not start."
        if self.clip_error is None:
            try:
                subject, reason = classify_scores(self.clip_scores(image))
            except Exception:
                reason = "Needs review. The CLIP subject check failed for this photo."
            else:
                if reason != REVIEW_REASON:
                    return subject, reason

        if self.face_error is None:
            try:
                if self.has_visible_face(image):
                    return "person detected", ""
            except self.cv2.error:
                pass
        return subject, reason

    def has_visible_face(self, image):
        gray = self.np.asarray(image.convert("L"))
        faces = self.face_detector.detectMultiScale(
            self.cv2.equalizeHist(gray),
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(22, 22),
        )
        return len(faces) > 0


def check_models(*, local_only):
    from PIL import Image

    # Exercise the actual inference code without opening user photos.
    image = Image.new("RGB", (240, 240), "#808080")
    checker = FamilyRelevance(local_only=local_only)
    failed = False
    for name, error, probe in (
        ("OpenCV face detector", checker.face_error, checker.has_visible_face),
        ("CLIP subject model", checker.clip_error, checker.clip_scores),
    ):
        if error is None:
            try:
                probe(image)
            except Exception as probe_error:
                error = probe_error
        if error is None:
            print(f"{name}: ready")
        else:
            failed = True
            print(f"{name}: {type(error).__name__}: {error}")
    return int(failed)


def classify_scores(scores):
    boundary = len(SHAREABLE)
    shareable = max(range(boundary), key=scores.__getitem__)
    other = max(range(boundary, len(LABELS)), key=scores.__getitem__)
    gap = scores[shareable] - scores[other]
    if gap >= REVIEW_MARGIN:
        return LABELS[shareable][0], ""
    if gap <= -REVIEW_MARGIN:
        label = LABELS[other][0]
        return label, f"Likely {label}. Add it manually if you want to share it."
    return LABELS[shareable if gap >= 0 else other][0], REVIEW_REASON


@lru_cache(maxsize=1)
def load_relevance():
    return FamilyRelevance(local_only=True)


CHECK = """    if not photo.reason:
        if relevance is None:
            photo.reason = "Needs manual review. The subject checker was unavailable."
        else:
            try:
                photo.subject, photo.reason = relevance.assess(image)
            except Exception:
                photo.reason = "Needs manual review. The subject check failed for this file."

"""
REPLACEMENTS = (
    (
        "from PIL import Image, ImageFilter, ImageOps, ImageStat, ImageTk\n",
        "from PIL import Image, ImageFilter, ImageOps, ImageStat, ImageTk\n"
        "\nfrom family_relevance import load_relevance\n",
    ),
    (
        "    suggested: bool = False\n",
        "    suggested: bool = False\n    subject: str = \"\"\n",
    ),
    (
        "def analyze(path: Path, root: Path, detector) -> Photo:",
        "def analyze(path: Path, root: Path, detector, relevance) -> Photo:",
    ),
    (
        "    return photo\n\n\ndef suggest(",
        CHECK + "    return photo\n\n\ndef suggest(",
    ),
    (
        '                photo.reason = "Suggested based on sharpness and exposure."',
        '                photo.reason = f"Suggested: {photo.subject}. Good sharpness and exposure."',
    ),
    (
        '                photo.reason = "Suggested as a distinct shot. Check image quality."',
        '                photo.reason = f"Suggested: {photo.subject}. Check image quality."',
    ),
    (
        "    photos = []\n    for number, path in enumerate(files, start=1):",
        """    if cancel.is_set():
        return [], None

    events.put("Loading the local photo subject checker…")
    relevance = None
    try:
        relevance = load_relevance()
    except Exception:
        subject_warning = "Subject checker unavailable. Add photos manually after review."
        warning = f"{warning} {subject_warning}" if warning else subject_warning

    photos = []
    for number, path in enumerate(files, start=1):""",
    ),
    (
        "        photos.append(analyze(path, root, detector))",
        "        photos.append(analyze(path, root, detector, relevance))",
    ),
)


def updated_source(source):
    for before, after in REPLACEMENTS:
        if source.count(before) != 1:
            raise ValueError(f"Expected this code exactly once: {before.splitlines()[0]}")
        source = source.replace(before, after, 1)
    compile(source, "app.py", "exec")
    return source


def install():
    app = Path(__file__).resolve().with_name("app.py")
    original = app.read_bytes()
    source = original.decode("utf-8-sig").replace("\r\n", "\n")
    if "from family_relevance import load_relevance" in source:
        print("The subject check is already installed in app.py.")
        return

    updated = updated_source(source)
    if b"\r\n" in original:
        updated = updated.replace("\n", "\r\n")
    encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    backup = app.with_name("app.before-relevance.py")
    if backup.exists():
        raise FileExistsError(f"A backup already exists at {backup}.")

    print("Downloading and loading the subject model. No photos are opened.", flush=True)
    checker = FamilyRelevance(local_only=False)
    if checker.clip_error is not None:
        raise RuntimeError(f"CLIP could not start: {checker.clip_error}")

    with backup.open("xb") as file:
        file.write(original)

    with NamedTemporaryFile(dir=app.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(updated.encode(encoding))
    try:
        os.replace(temporary, app)
    finally:
        temporary.unlink(missing_ok=True)

    print(f"Updated {app.name}. Original saved as {backup.name}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--install", action="store_true", help="Update the adjacent app.py.")
    commands.add_argument("--check", action="store_true", help="Check both models offline.")
    commands.add_argument("--download-model", action="store_true", help="Download missing CLIP files and check both models.")
    args = parser.parse_args()
    if args.check or args.download_model:
        raise SystemExit(check_models(local_only=not args.download_model))
    if args.install:
        try:
            install()
        except (OSError, ValueError, ImportError, RuntimeError) as error:
            parser.exit(1, f"Could not install the upgrade: {error}\n")
    else:
        parser.print_help()
