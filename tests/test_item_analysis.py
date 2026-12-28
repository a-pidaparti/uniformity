from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import UploadFile
from PIL import Image

from closet.app import create_app
from closet.photos import MAX_UPLOAD, decode_upload


class ItemAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        with patch.dict(os.environ, {"CLOSET_DATA_DIR": str(self.root)}):
            app = create_app()
        self.analyze = next(route.endpoint for route in app.routes if route.path == "/items/analyze")
        self.enterContext(patch("closet.photos._recent", {}))
        self.run_cli = self.enterContext(patch("closet.codex.run_codex"))

    def photo(self):
        image = BytesIO()
        garment = Image.new("RGBA", (2000, 1000))
        garment.paste("navy", (100, 100, 1900, 900))
        garment.save(image, "PNG")
        image.seek(0)
        return UploadFile(image, filename="shirt.png")

    def test_malformed_response_and_cli_failure_clean_up(self):
        self.run_cli.side_effect = [{"problem": None}, RuntimeError("CLI failed")]
        for _ in range(2):
            self.assertEqual(self.analyze(self.photo()).status_code, 422)
            self.assertFalse(self.run_cli.call_args.args[1].exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_iphone_multiframe_jpeg_uses_oriented_primary_image(self):
        primary = Image.new("RGB", (80, 40), "red")
        exif = primary.getexif()
        exif[274] = 6
        data = BytesIO()
        primary.save(data, "MPO", save_all=True, exif=exif,
                     append_images=[Image.new("RGB", primary.size, "blue")])
        mime, image = decode_upload(data.getvalue(), "photo.jpeg")
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(image.size, (40, 80))
        self.assertGreater(image.getpixel((0, 0))[0], 240)

    def test_heic_exif_rotation(self):
        image = Image.new("RGB", (80, 40), "navy")
        exif = image.getexif()
        exif[274] = 6
        buffer = BytesIO()
        image.save(buffer, "HEIF", exif=exif)
        _, normalized = decode_upload(buffer.getvalue(), "photo.HEIC")
        self.assertEqual(normalized.size, (40, 80))

    def test_reject_invalid_uploads_before_cli(self):
        for data in (b"invalid", b"x" * (MAX_UPLOAD + 1)):
            response = self.analyze(UploadFile(BytesIO(data), filename="image.png"))
            self.assertEqual(response.status_code, 422)
        self.run_cli.assert_not_called()
