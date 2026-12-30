"""Read a photo's local capture time using its already-open EXIF metadata."""

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path


_EXIF_IFD = 0x8769
_DATE_TIME_ORIGINAL = 0x9003
_DATE_TIME_DIGITIZED = 0x9004


def photo_date(path: Path, exif) -> datetime | None:
    """Prefer camera wall-clock time, then the file's local modification time."""
    # Pillow reads the nested directory lazily. A broken offset should not
    # prevent us from checking flat tags on the same photo.
    try:
        nested = exif.get(_EXIF_IFD) if exif is not None else None
        if not isinstance(nested, Mapping) and hasattr(exif, "get_ifd"):
            nested = exif.get_ifd(_EXIF_IFD)
    except Exception:
        nested = None

    for tag in (_DATE_TIME_ORIGINAL, _DATE_TIME_DIGITIZED):
        for tags in (nested, exif):
            if tags is None:
                continue
            try:
                value = tags.get(tag)
            except Exception:
                # Individual fields can also fail while Pillow decodes them.
                continue
            if isinstance(value, bytes):
                value = value.decode("ascii", errors="replace")
            if isinstance(value, str):
                try:
                    return datetime.strptime(value.strip(" \x00"), "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    continue

    try:
        return datetime.fromtimestamp(path.stat().st_mtime)
    except (OSError, OverflowError, ValueError):
        return None
