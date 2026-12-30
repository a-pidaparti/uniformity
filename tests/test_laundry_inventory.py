import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session
from sqlalchemy import select
from sqlalchemy.orm import Session

from closet.app import create_app
from closet.models import Draft, Item
from closet.storage import make_engine, write_transaction
from scripts.closet_mcp import create_server


class WardrobeTests(unittest.TestCase):
    origin = "http://127.0.0.1:8080"
    auth = {"Authorization": "Bearer first"}

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.engine = make_engine(self.root)
        self.addCleanup(self.engine.dispose)

    def client(self, token="first", owner="", root=None):
        with patch.dict(os.environ, CLOSET_DATA_DIR=str(root or self.root),
                        CLOSET_PUBLIC_ORIGIN=self.origin, CLOSET_QUERY_TOKEN=token,
                        CLOSET_TAILSCALE_USER=owner):
            app = create_app()
        return self.enterContext(TestClient(app, base_url=self.origin, headers={"Origin": self.origin}))

    def audit(self):
        with Session(self.engine) as db:
            item = db.scalars(select(Item)).one()
            return item.clean_count, item.dirty_count, item.last_dirty_at, item.revision

    def test_migration_preserves_stacks_and_references(self):
        config = Config("alembic.ini")
        with self.engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "0006")
            for dirty in (0, 1):
                conn.exec_driver_sql("""
                    INSERT INTO item (id, name, category, subtype, brand, color, tags, notes,
                                      created_at, dirty, revision, quantity)
                    VALUES (?, 'Jacket', 'shirt', '', '', '', '', '', '2026-01-01', ?, 1, 3)
                """, (str(dirty), dirty))
            conn.exec_driver_sql("INSERT INTO outfit VALUES ('outfit', 'Favorite', '', 1, '2026-01-01')")
            conn.exec_driver_sql("INSERT INTO outfit_item VALUES ('outfit', 'shirt', '1')")
            command.upgrade(config, "head")
            self.assertEqual(conn.exec_driver_sql("PRAGMA foreign_key_check").all(), [])
            self.assertEqual(conn.exec_driver_sql(
                "SELECT dirty_count, last_dirty_at FROM item ORDER BY id"
            ).all(), [(0, None), (3, None)])
            command.downgrade(config, "0006")
            self.assertEqual(conn.exec_driver_sql("SELECT dirty FROM item ORDER BY id").all(), [(0,), (1,)])

    def test_deployed_layers_upgrade(self):
        config = Config("alembic.ini")
        with self.engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "0008")
            conn.exec_driver_sql("ALTER TABLE item DROP COLUMN last_dirty_at")
            conn.exec_driver_sql("""
                INSERT INTO item (id, name, category, subtype, brand, color, tags, notes,
                                  created_at, revision, quantity, dirty_count)
                VALUES ('a', 'Shell', 'overlayer', '', '', '', '', '', '2026-01-01', 5, 3, 1)
            """)
            command.upgrade(config, "head")
        self.assertEqual(self.audit(), (2, 1, None, 5))

    def test_laundry_bounds_edits_and_audit(self):
        client = self.client()
        data = dict(name="Shirt", category="shirt", quantity=3)
        html = client.post("/items", data=data).text
        self.assertIn(">3</span>", html)
        self.assertEqual(self.audit(), (3, 0, None, 1))
        key = client.get("/api/closet", headers=self.auth).json()["items"][0]["id"]

        def mark(state):
            return client.post("/items/laundry", data={"ids": [key, key], "state": state})

        times = [f"2026-12-28T00:00:0{i}+00:00" for i in range(1, 5)]
        with patch("closet.app.now", side_effect=times) as clock:
            self.assertIn(">2</span>", mark("dirty").text)
            self.assertEqual(self.audit(), (2, 1, times[0], 2))
            self.assertIn(">3</span>", client.post("/laundry/wash-all").text)
            client.post("/laundry/wash-all")
            self.assertEqual(self.audit(), (3, 0, times[0], 3))
            mark("dirty")
            self.assertEqual(self.audit(), (2, 1, times[1], 4))
            for state in ("clean", "dirty"):
                self.assertIn(key, client.get("/?state=" + state).text)
            with patch("closet.codex.suggest_outfit", return_value={}) as suggest:
                client.post("/outfits/suggest")
                self.assertEqual([i.id for i in suggest.call_args.args[0]["shirt"]], [key])
                mark("dirty")
                self.assertIn(">0</span>", mark("dirty").text)
                mark("dirty")
                self.assertEqual(self.audit(), (0, 3, times[3], 6))
                client.post("/outfits/suggest")
                self.assertEqual(suggest.call_args.args[0]["shirt"], [])
            self.assertEqual(clock.call_count, 4)

        client = self.client()
        self.assertIn(">0</span>", client.get("/").text)
        detail = "/items/" + key
        for route in ("/", detail, "/api/closet"):
            response = client.get(route, headers=self.auth)
            self.assertNotIn(times[3], response.text)
            self.assertNotIn("last_dirty_at", response.text)
        client.post(detail, data=dict(data, quantity=2, revision=6))
        self.assertEqual(self.audit(), (0, 2, times[3], 7))
        client.post(detail, data=dict(data, quantity=5, revision=7))
        self.assertEqual(self.audit(), (3, 2, times[3], 8))
        client.post(detail + "/membership", data=dict(action="archive", revision=8))
        self.assertEqual(mark("dirty").status_code, 409)
        self.assertEqual(self.audit(), (3, 2, times[3], 9))

    def test_query_isolation(self):
        first = self.client(owner="owner")
        second = self.client("second", "another", self.root / "other")
        with write_transaction(self.engine) as db:
            db.add(Item(name="Private shirt", category="shirt"))
        url = "/api/closet"
        other_auth = {"Authorization": "Bearer second"}
        self.assertEqual(self.client("").get(url, headers=self.auth).status_code, 401)
        self.assertEqual(first.get(url, headers=other_auth).status_code, 401)
        self.assertEqual(second.get(url, headers=self.auth).status_code, 401)
        self.assertEqual(second.get(url, headers=other_auth).json()["items"], [])
        self.assertEqual(first.get(url, headers=self.auth).json()["items"][0]["name"], "Private shirt")
        self.assertEqual(first.get(url, headers=list(self.auth.items()) * 2).status_code, 401)
        self.assertEqual(first.get(url, headers={**self.auth, "Tailscale-User-Login": "another"}).status_code, 403)
        self.assertEqual(first.get("/", headers=self.auth).status_code, 403)
        self.assertEqual(first.post("/items", headers=self.auth).status_code, 403)

    def test_mcp_reads_live_inventory(self):
        client = self.client()
        with patch.dict(os.environ, CLOSET_HOST="127.0.0.1", CLOSET_QUERY_TOKEN="first"):
            server = create_server()

        def local_get(url, *, headers, params, **kwargs):
            self.assertEqual(url, self.origin + "/api/closet")
            self.assertFalse(kwargs["follow_redirects"])
            return client.get(url, headers=headers, params=params)

        async def exercise():
            async with create_connected_server_and_client_session(server) as session:
                tools = (await session.list_tools()).tools
                self.assertEqual([tool.name for tool in tools], ["searchCloset"])
                self.assertTrue(tools[0].annotations.readOnlyHint)

                async def jackets():
                    result = await session.call_tool("searchCloset", {"q": "jacket", "color": "black"})
                    self.assertFalse(result.isError)
                    return result.structuredContent["items"]

                self.assertEqual(await jackets(), [])
                client.post("/items", data=dict(name="Bomber", color="Black", category="shirt",
                                                subtype="Jacket", quantity=3))
                item, = await jackets()
                self.assertEqual((item["name"], item["clean_count"]), ("Bomber", 3))
                client.post("/items/laundry", data=dict(ids=item["id"], state="dirty"))
                self.assertEqual((await jackets())[0]["clean_count"], 2)
                client.post("/items/" + item["id"] + "/membership", data=dict(action="archive", revision=2))
                self.assertEqual(await jackets(), [])

        with patch("scripts.closet_mcp.httpx.get", side_effect=local_get):
            asyncio.run(exercise())

    def test_context_and_layer_queries_use_active_wardrobe(self):
        client = self.client()
        client.post("/items", data=dict(name="Shell", category="overlayer", contexts=["gym", "lounge"],
                                        size="XL", brand="Example", color="Black"))
        client.post("/items", data=dict(name="Tee", category="underlayer", contexts=["gym"]))
        for term in ("GYM", "lounge", "XL", "example"):
            params = dict(q=term, category="overlayer")
            page = client.get("/api/closet", headers=self.auth, params=params).json()
            self.assertEqual([row["name"] for row in page["items"]], ["Shell"])
        self.assertEqual(client.get("/api/closet?q=work", headers=self.auth).json()["items"], [])

    def test_query_after_change_and_pagination(self):
        client = self.client()

        def query(**params):
            response = client.get("/api/closet", params=params, headers=self.auth)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers["Cache-Control"])
            return response.json()

        with write_transaction(self.engine) as db:
            db.add(Draft(id="draft", filename="Jacket", width=1, height=1, original_type="image/png"))
            db.add(Item(name="Archived jacket", color="black", category="shirt", archived_at="2026-01-01"))
        filters = dict(q="jacket", color="black")
        self.assertEqual(query(**filters), {"items": [], "next_offset": None})
        for name, color in [("Denim jacket", "Blue"), ("Bomber", "Black"), ("Rain jacket", "Jet black")]:
            client.post("/items", data=dict(name=name, color=color, category="shirt", subtype="Jacket",
                                            quantity=3, notes="Private notes"))
        self.assertEqual(len(query()["items"]), 3)
        first = query(**filters, limit=1)
        self.assertEqual(first["next_offset"], 1)
        second = query(**filters, limit=1, offset=first["next_offset"])
        self.assertIsNone(second["next_offset"])
        self.assertEqual({first["items"][0]["name"], second["items"][0]["name"]}, {"Bomber", "Rain jacket"})
        self.assertFalse(query(name="%")["items"])
        self.assertFalse(query(category="pants")["items"])
        key = query(name="rain", category="shirt", color="BLACK")["items"][0]["id"]
        client.post("/items/laundry", data=dict(ids=key, state="dirty"))
        item = query(name="Rain")["items"][0]
        self.assertEqual((item["quantity"], item["clean_count"], item["dirty_count"]), (3, 2, 1))
        self.assertNotIn("notes", item)
        self.assertNotIn("last_dirty_at", item)
        for params in ({"limit": 101}, {"limit": 0}, {"offset": -1}, {"offset": 2**64}):
            self.assertEqual(client.get("/api/closet", params=params, headers=self.auth).status_code, 422)
