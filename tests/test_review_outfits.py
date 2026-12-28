from collections import OrderedDict
from datetime import datetime, timezone
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageChops

from closet import codex, weather
from closet.app import create_app


class ReviewAndOutfits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.origin = "http://127.0.0.1:8080"
        with patch.dict(os.environ, {"CLOSET_DATA_DIR": str(self.root),
                                     "CLOSET_PUBLIC_ORIGIN": self.origin, "CLOSET_TAILSCALE_USER": ""}):
            app = create_app()
        self.client = self.enterContext(TestClient(app, base_url=self.origin, headers={"Origin": self.origin}))
        buffer = BytesIO()
        garment = Image.new("RGBA", (64, 64))
        garment.paste("navy", (8, 8, 56, 56))
        garment.save(buffer, "PNG")
        self.photo = buffer.getvalue()
        self.enterContext(patch("closet.photos._recent", OrderedDict()))
        self.generator = self.enterContext(patch("closet.codex.generate_catalog", side_effect=self.generate))

    @staticmethod
    def generate(path):
        image = Image.new("RGB", (512, 512), "#eeeeee")
        image.paste("black", (80, 60, 432, 452))
        image.paste("orange", (180, 160, 332, 220))
        image.save(path.with_name("catalog.png"))
        return dict(name="Navy shirt", category="shirt", size=" XL ", color=" ", tags="x" * 301)

    def upload(self, key, data=None):
        return self.client.post("/review", data={"key": key},
                                files={"photo": ("shirt.png", data or self.photo, "image/png")})

    def test_batch_and_eligibility(self):
        keys = [uuid4().hex for _ in range(3)]
        for key in keys:
            self.assertEqual(self.upload(key).status_code, 200)
        self.assertEqual(self.upload(uuid4().hex, b"invalid").status_code, 422)
        path = "/review/" + keys[0]
        for count in ("0", "-1", "1.5"):
            self.assertEqual(self.client.post(path + "/quantity", data={"quantity": count}).status_code, 422)
        self.client.post(path + "/quantity", data={"quantity": 3})
        self.upload(keys[0])
        review = self.client.get("/review").text
        self.assertIn("Review (3)", review)
        self.assertIn('name="quantity" min="1" step="1" required value="3"', review)
        self.assertIn("0 items", self.client.get("/").text)
        self.assertNotIn(keys[0], self.client.get("/outfits/new").text)
        self.assertEqual(self.client.post("/outfits", data={"name": "Test", "shirt": keys[0]}).status_code, 405)
        with patch("closet.codex.run_codex", side_effect=RuntimeError):
            self.assertEqual(self.client.post(path + "/analyze").json()["size"], "XL")
        for _ in range(2):
            self.client.post(path + "/approve", data={"name": "Shirt", "category": "shirt"})
        inventory = self.client.get("/").text
        self.assertIn("1 item", inventory)
        self.assertIn("3 clean · 0 dirty · 3 owned", inventory)
        self.assertEqual(self.client.get("/outfits/new").text.count('name="shirt" value="' + keys[0] + '"'), 1)
        self.assertIn("Review (2)", self.client.get("/review").text)
        self.client.post("/review/" + keys[2] + "/approve", data={"name": "Jeans", "category": "pants"})
        self.assertIn("Jeans</a></h2>", self.client.get("/").text)
        self.client.post("/review/" + keys[1] + "/discard")
        self.assertFalse((self.root / "media" / keys[1]).exists())
        self.assertNotIn(keys[1], self.client.get("/review").text)

    def test_single_quantity_and_outfit_reference(self):
        ids = {}
        for category in ("shirt", "pants", "shoes"):
            result = self.client.post("/items", data={"name": category, "category": category, "quantity": 3})
            self.assertEqual(result.status_code, 200)
            inventory = self.client.get("/?category=" + category).text
            ids[category] = inventory.split('href="/items/')[2].split('"')[0]
        self.assertEqual(self.client.post("/outfits", data=ids).status_code, 405)
        self.assertIn('id="preview"', self.client.get("/outfits").text)
        shirt = "/items/" + ids["shirt"]
        self.client.post(shirt, data={"name": "shirt", "category": "shirt", "quantity": 2, "revision": 1})
        self.assertIn("2 clean · 0 dirty · 2 owned", self.client.get("/").text)
        stale = self.client.post(shirt, data={"name": "shirt", "category": "shirt", "revision": 1},
                                 files={"photo": ("new.png", self.photo)})
        self.assertEqual(stale.status_code, 409)
        self.assertFalse(any((self.root / "media").iterdir()))
        self.assertIn(ids["shirt"], self.client.get("/outfits").text)
        self.client.post("/items/laundry", data={"ids": ids["shirt"], "state": "dirty"})
        self.assertIn(ids["shirt"], self.client.get("/outfits/new").text)
        self.client.post("/items/laundry", data={"ids": ids["shirt"], "state": "dirty"})
        self.assertNotIn(ids["shirt"], self.client.get("/outfits/new").text)

    @patch.dict(os.environ, CLOSET_QUERY_TOKEN="test")
    def test_laundry_per_copy(self):
        fields = {"name": "Tee", "category": "shirt", "quantity": 3}
        self.client.post("/items", data=fields)

        def inventory():
            return self.client.get("/api/closet", headers={"Authorization": "Bearer test"}).json()["items"][0]

        key = inventory()["id"]
        path = "/items/" + key

        def check(clean):
            item = inventory()
            self.assertEqual((item["quantity"], item["clean_count"], item["dirty_count"]), (3, clean, 3 - clean))
            self.assertIn(f'aria-hidden="true">{clean}</span>', self.client.get("/").text)
            self.assertIn(f"{clean} clean · {3 - clean} dirty · 3 owned", self.client.get(path).text)
            self.assertEqual(key in self.client.get("/?state=clean").text, clean > 0)
            self.assertEqual(key in self.client.get("/?state=dirty").text, clean < 3)
            self.assertEqual(key in self.client.get("/outfits").text, clean > 0)

        check(3)
        for clean in (2, 1, 0, 0):
            response = self.client.post("/items/laundry?q=Tee", data={"ids": key, "state": "dirty"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.url.params["q"], "Tee")
            check(clean)
        self.assertIn('value="dirty" disabled>Mark dirty', response.text)
        self.assertNotIn("Mark clean", response.text)
        self.assertNotIn('value="clean">Mark', self.client.get(path).text)
        self.client.post("/laundry/wash-all")
        check(3)

    def test_wash_all_across_filters(self):
        keys = {}
        for name in ("Tee", "Polo", "Old"):
            self.client.post("/items", data={"name": name, "category": "shirt", "quantity": 2})
            key = self.client.get("/?q=" + name).text.split('href="/items/')[2].split('"')[0]
            keys[name] = key
            self.client.post("/items/laundry", data={"ids": key, "state": "dirty"})
        self.client.post("/items/laundry", data={"ids": keys["Polo"], "state": "dirty"})
        old = "/items/" + keys["Old"]
        self.client.post(old + "/membership", data={"action": "archive", "revision": 2})
        page = self.client.get("/?q=Tee").text
        self.assertIn("Wash all dirty clothes (3)", page)
        self.assertNotIn('type="checkbox"', page)
        washed = self.client.post("/laundry/wash-all?q=Tee")
        self.assertEqual(washed.url.params["q"], "Tee")
        self.assertNotIn("Wash all", washed.text)
        self.assertEqual(self.client.get("/").text.count("2 clean · 0 dirty · 2 owned"), 2)
        restored = self.client.post(old + "/membership", data={"action": "restore", "revision": 3})
        self.assertIn("1 clean · 1 dirty · 2 owned", restored.text)

    def test_resize_and_archive_laundry(self):
        fields = {"name": "Tee", "category": "shirt"}
        page = self.client.post("/items", data=fields).text
        self.assertNotIn('class="clean-count"', page)
        key = page.split('href="/items/')[2].split('"')[0]
        path = "/items/" + key
        laundry = {"ids": key, "state": "dirty", "back": "item"}
        self.assertIn('value="dirty" disabled>Mark dirty', self.client.post("/items/laundry", data=laundry).text)
        page = self.client.post(path, data=dict(fields, quantity=3, revision=2)).text
        self.assertIn("2 clean · 1 dirty · 3 owned", page)
        self.client.post("/items/laundry", data=laundry)
        page = self.client.post(path, data=dict(fields, quantity=1, revision=4)).text
        self.assertIn('value="dirty" disabled>Mark dirty', page)
        self.client.post(path + "/membership", data={"action": "archive", "revision": 5})
        self.assertEqual(self.client.post("/items/laundry", data=laundry).status_code, 409)

    def test_inventory_context_search(self):
        contexts = ["work", "bar", "gym", "lounge", "other"]
        self.client.post("/items", data={"name": "Chinos", "category": "pants"})
        self.client.post("/items", data={"name": "Tank", "category": "shirt", "quantity": 2,
                                          "contexts": contexts, "tags": "breathable"})
        for term in [*contexts, "  GYM ", "Loun", "breathable"]:
            page = self.client.get("/", params={"q": term, "state": "clean"}).text
            self.assertIn("Tank</a>", page)
            self.assertNotIn("Chinos</a>", page)
        key = page.split('href="/items/')[2].split('"')[0]
        for remaining in (1, 0):
            self.client.post("/items/laundry", data={"ids": key, "state": "dirty"})
            self.assertEqual("Tank</a>" in self.client.get("/?q=gym&state=clean").text, remaining > 0)
            self.assertIn("Tank</a>", self.client.get("/?q=lounge&state=dirty").text)
        self.assertNotIn("Tank</a>", self.client.get("/?q=gym&category=pants").text)
        washed = self.client.post("/laundry/wash-all?q=gym&state=clean")
        self.assertIn("Tank</a>", washed.text)

    def test_contexts_and_private_inventory(self):
        self.client.post("/items", data={"name": "Denim jacket", "category": "shirt", "color": "Black",
                                          "brand": "BrandExample", "tags": "TagExample", "size": "XL",
                                          "contexts": ["work", "lounge"]})
        inventory = self.client.get("/").text
        self.assertIn("Denim jacket", inventory)
        self.assertIn("<p>XL</p>", inventory)
        for value in ("Black", "BrandExample", "TagExample", "Lounge"):
            self.assertNotIn(value, inventory)
        url = "/api/closet"
        headers = {"Authorization": "Bearer first"}
        self.assertEqual(self.client.get(url, headers=headers).status_code, 401)
        with patch.dict(os.environ, CLOSET_QUERY_TOKEN="first"):
            self.assertEqual(self.client.get(url).status_code, 401)
            self.assertEqual(self.client.get(url, headers={"Authorization": "Bearer second"}).status_code, 401)
            item = self.client.get(url, headers=headers).json()["items"][0]
            self.assertEqual(item["color"], "Black")
            self.assertEqual(item["contexts"], ["work", "lounge"])
            path = "/items/" + item["id"]
            endpoint = path + "/context"
            self.assertNotIn('class="contexts"', self.client.get("/").text)
            self.assertEqual(self.client.get("/items/new").text.count('type="checkbox" name="contexts"'), 5)
            self.client.post(endpoint, data={"context": "bar", "selected": "true"})
            self.client.post(endpoint, data={"context": "work", "selected": "false"})
            self.assertIn('value="bar" checked', self.client.get(path).text)
            results = self.client.get(url, headers=headers, params={"color": "black", "name": "jacket"}).json()
            self.assertEqual(results["items"][0]["contexts"], ["bar", "lounge"])
            self.assertEqual(self.client.get(url, headers=headers, params={"color": "red"}).json()["items"], [])
            self.assertEqual(self.client.post(endpoint, data={"context": "dirty"}).status_code, 422)

    def test_catalog_preview_and_approval(self):
        response = self.client.post("/items/preview", files={"photo": ("shirt.png", self.photo)})
        preview = Image.open(BytesIO(response.content))
        catalog_id = response.headers["X-Catalog-Id"]
        details = self.client.post("/items/analyze", data={"catalog_id": catalog_id}).json()
        self.assertEqual(details, {"name": "Navy shirt", "category": "shirt", "size": "XL"})
        result = self.client.post("/items", data={**details, "catalog_id": catalog_id})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(preview.getpixel((0, 0)), (242, 242, 242))
        self.assertGreater(preview.getpixel((800, 600))[0], 200)
        key = uuid4().hex
        self.assertEqual(self.upload(key).status_code, 200)
        self.client.post("/review/" + key + "/approve", data={"name": "Shirt", "category": "shirt"})
        saved = Image.open(BytesIO(self.client.get("/media/" + key + "/display").content))
        self.assertIsNone(ImageChops.difference(preview, saved).getbbox())
        self.assertFalse((self.root / "media" / key / "original").exists())
        self.generator.assert_called_once()

        self.generator.side_effect = codex.Retake("Take a clearer photo of the print.")
        rejected = self.upload(uuid4().hex, self.photo + b"other")
        self.assertEqual(rejected.status_code, 422)
        self.assertIn("print", rejected.json()["detail"])

    def test_layer_categories_and_outfit(self):
        ids = {}
        for category, name in (("overlayer", "Hoodie"), ("underlayer", "Tee"),
                               ("pants", "Jeans"), ("shoes", "Boots")):
            response = self.client.post("/items", data={"name": name, "category": category})
            self.assertEqual(response.status_code, 200)
            page = self.client.get("/?category=" + category).text
            self.assertIn("1 item", page)
            self.assertIn(name + "</a>", page)
            ids[category] = page.split('href="/items/')[2].split('"')[0]
        picker = self.client.get("/outfits").text
        for slot in ("overlayer", "underlayer"):
            self.assertIn(slot, codex.ITEM_FIELDS["category"]["enum"])
            self.assertIn(f'name="{slot}" value="{ids[slot]}"', picker)
            self.assertIn(f'value="{slot}" selected', self.client.get("/items/" + ids[slot]).text)
        with patch("closet.codex.run_codex") as cli:
            cli.return_value = dict(ids, shirt=None, watch=None, why="Hoodie over a tee.")
            result = self.client.post("/outfits/suggest", data={"underlayer": ids["underlayer"]})
            self.assertEqual(result.json(), cli.return_value)
            self.assertIn('"pinned_slots": ["underlayer"]', cli.call_args.args[3])
        self.client.post("/items/laundry", data={"ids": ids["overlayer"], "state": "dirty"})
        self.assertNotIn(ids["overlayer"], self.client.get("/outfits").text)
        self.assertEqual(self.client.post("/outfits/suggest").status_code, 503)

    def test_context_and_forecast(self):
        ids = {}
        for category in ("shirt", "pants", "shoes"):
            key = uuid4().hex
            ids[category] = key
            self.upload(key)
            self.client.post("/review/" + key + "/approve", data={"name": category, "category": category})
        self.client.post("/items/" + ids["shirt"] + "/context", data={"context": "work"})
        with patch("closet.weather.forecast") as provider, patch("closet.codex.run_codex") as cli:
            cli.return_value = dict(ids, overlayer=None, underlayer=None, watch=None, why="Appropriate for the setting.")
            self.client.post("/outfits/suggest", data={"context": " "})
            provider.assert_not_called()
            self.assertNotIn("wearing_context", cli.call_args.args[3])
            self.assertIn('"contexts": ["work"]', cli.call_args.args[3])
            self.assertEqual(self.client.post("/outfits/suggest", data={"context": "x" * 501}).status_code, 422)
            for conditions in ("Cold rain", "Hot and dry"):
                provider.return_value = {"conditions": conditions, "location": "Private city", "date": "2026-12-28"}
                token = self.client.post("/outfits/forecast", data={"location": "Private city"}).json()["token"]
                result = self.client.post("/outfits/suggest", data={"context": " Dinner ", "forecast_token": token,
                                                                    "shoes": ids["shoes"]})
                self.assertEqual(result.json()["shoes"], ids["shoes"])
                prompt = cli.call_args.args[3]
                self.assertIn(conditions, prompt)
                self.assertIn('"wearing_context": "Dinner"', prompt)
                self.assertNotIn("Private city", prompt)
            provider.side_effect = weather.WeatherError("Unavailable")
            self.assertEqual(self.client.post("/outfits/forecast", data={"location": "Unknown"}).status_code, 422)

    def test_forecast_local_day(self):
        place = {"name": "Test", "latitude": 0, "longitude": 0}
        daily = {"time": ["2026-01-02"], "temperature_2m_min": [4], "temperature_2m_max": [11],
                 "precipitation_probability_max": [80], "wind_speed_10m_max": [23]}
        with patch("closet.weather.fetch", side_effect=[{"results": [place]}, {"utc_offset_seconds": 36000, "daily": daily}]), patch("closet.weather.datetime") as clock:
            clock.now.side_effect = lambda tz: datetime(2026, 1, 1, 20, tzinfo=timezone.utc).astimezone(tz)
            self.assertEqual(weather.forecast("Test")["date"], "2026-01-02")
