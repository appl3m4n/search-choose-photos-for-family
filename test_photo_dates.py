import os
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from photo_dates import photo_date


class PhotoDateTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "photo.jpg"

    def test_jpeg_with_nested_camera_dates(self):
        exif = Image.Exif()
        exif[0x8769] = {0x9003: "2020:02:29 09:08:07", 0x9004: "2022:03:04 12:00:00"}
        stream = BytesIO()
        Image.new("RGB", (8, 8)).save(stream, "JPEG", exif=exif)
        with Image.open(stream) as source:
            result = photo_date(self.path, source.getexif())
        self.assertEqual(result, datetime(2020, 2, 29, 9, 8, 7))

    def test_flat_original_precedes_nested_digitized(self):
        tags = {0x9003: b"2018:12:31 23:59:58\x00", 0x8769: {0x9004: "2022:03:04 12:00:00"}}
        self.assertEqual(photo_date(self.path, tags), datetime(2018, 12, 31, 23, 59, 58))

    def test_invalid_original_uses_digitized(self):
        tags = {0x9003: "2021:02:29 09:08:07", 0x9004: "2019:11:08 07:06:05"}
        self.assertEqual(photo_date(self.path, tags), datetime(2019, 11, 8, 7, 6, 5))

    def test_bad_field_does_not_hide_nested_digitized(self):
        class BadField(dict):
            def get(self, tag):
                if tag == 0x9003:
                    raise IndexError("Corrupt field")
                return super().get(tag)

        tags = BadField({0x8769: {0x9004: "2022:03:04 12:00:00"}})
        self.assertEqual(photo_date(self.path, tags), datetime(2022, 3, 4, 12))

    def test_corrupt_or_absent_dates_use_modification_time(self):
        class DamagedExif(dict):
            def get_ifd(self, tag):
                raise OSError("Broken EXIF offset")

        self.path.touch()
        os.utime(self.path, (1_670_000_000, 1_680_000_000))
        damaged = DamagedExif({0x9003: b"\xff", 0x9004: 42, 0x0132: "1999:12:31 23:59:59"})
        for tags in (None, {}, damaged):
            with self.subTest(tags=tags):
                self.assertEqual(photo_date(self.path, tags), datetime.fromtimestamp(1_680_000_000))

    def test_no_date_and_missing_file(self):
        self.assertIsNone(photo_date(self.path, {0x9003: "0000:00:00 00:00:00"}))
