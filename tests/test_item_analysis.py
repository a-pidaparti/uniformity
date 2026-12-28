from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import UploadFile
from PIL import Image

from closet import codex
from closet.app import create_app
from closet.photos import MAX_UPLOAD


class ItemAnalysisTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        with patch.dict(os.environ, {"CLOSET_DATA_DIR": root.name}):
            app = create_app()
        self.analyze = next(route.endpoint for route in app.routes if route.path == "/items/analyze")
        self.run_cli = patch("closet.codex.run_codex").start()
        self.addCleanup(patch.stopall)
        self.result = dict(name="Navy shirt", category="shirt", color="Navy", subtype="T-shirt",
                           size=None, brand=None, tags="casual")
        self.run_cli.return_value = self.result

    def photo(self):
        image = BytesIO()
        Image.new("RGB", (2000, 1000), "navy").save(image, "PNG")
        image.seek(0)
        return UploadFile(image, filename="shirt.png")

    def test_analysis_is_temporary(self):
        def inspect(executable, folder, schema, prompt, path):
            with Image.open(path) as image:
                self.assertEqual(image.size, (1600, 800))
            return self.result

        self.run_cli.side_effect = inspect
        self.assertEqual(self.analyze(self.photo()), {
            "name": "Navy shirt", "category": "shirt", "color": "Navy",
            "subtype": "T-shirt", "tags": "casual",
        })
        self.assertFalse(self.run_cli.call_args.args[1].exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_partial_response_filters_invalid_values(self):
        self.result.update(category="unknown", name="x" * 121, size=" XL ", color=" ")
        result = self.analyze(self.photo())
        self.assertEqual(result, {"size": "XL", "subtype": "T-shirt", "tags": "casual"})

    def test_malformed_response_and_cli_failure_clean_up(self):
        self.result["tags"] = []
        with self.assertRaises(codex.SuggestionError):
            self.analyze(self.photo())
        self.assertFalse(self.run_cli.call_args.args[1].exists())
        self.run_cli.side_effect = RuntimeError("CLI failed")
        with self.assertRaises(codex.SuggestionError):
            self.analyze(self.photo())
        self.assertFalse(self.run_cli.call_args.args[1].exists())

    def test_reject_invalid_uploads_before_cli(self):
        for data in (b"invalid", b"x" * (MAX_UPLOAD + 1)):
            response = self.analyze(UploadFile(BytesIO(data), filename="image.png"))
            self.assertEqual(response.status_code, 422)
        self.run_cli.assert_not_called()
