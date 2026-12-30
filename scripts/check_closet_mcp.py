"""Verify the stdio bridge against a disposable wardrobe with no live credentials."""
import asyncio
import os
from pathlib import Path
from secrets import token_urlsafe
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import uvicorn

from closet.app import create_app


async def verify(session, client):
    await session.initialize()
    tools = (await session.list_tools()).tools
    if len(tools) != 1 or tools[0].name != "searchCloset" or not tools[0].annotations.readOnlyHint:
        raise RuntimeError("Expected only the read-only searchCloset tool")

    async def check(stage, expected):
        result = await session.call_tool("searchCloset", {"q": "jacket", "color": "black"})
        if result.isError:
            raise RuntimeError("searchCloset failed")
        page = result.structuredContent
        rows = page["items"]
        actual = [(i["name"], i["quantity"], i["clean_count"], i["dirty_count"]) for i in rows]
        if actual != expected or page["next_offset"] is not None:
            raise RuntimeError(f"Unexpected query result at {stage}")
        print(f"{stage:16}", actual or "No matches", flush=True)
        return rows

    print('searchCloset(q="jacket", color="black")    Name, owned, clean, dirty')
    await check("Before", [])
    for name, color in [("Rain shell", "Blue"), ("Bomber", "Black")]:
        response = await client.post("/items", data=dict(name=name, subtype="Jacket", color=color,
                                                        category="overlayer", quantity=3))
        response.raise_for_status()
    item, = await check("After adding", [("Bomber", 3, 3, 0)])
    response = await client.post("/items/laundry", data={"ids": item["id"], "state": "dirty"})
    response.raise_for_status()
    await check("After wearing", [("Bomber", 3, 2, 1)])
    response = await client.post(f"/items/{item['id']}/membership", data={"action": "archive", "revision": 2})
    response.raise_for_status()
    await check("After archiving", [])


async def main():
    with TemporaryDirectory() as root, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
        origin = f"http://{host}:{port}"
        bridge = dict(CLOSET_HOST=host, CLOSET_QUERY_PORT=str(port), CLOSET_QUERY_TOKEN=token_urlsafe())
        with patch.dict(os.environ, **bridge, CLOSET_PUBLIC_ORIGIN=origin, CLOSET_TAILSCALE_USER="",
                        CLOSET_CHATGPT_CLIENT_ID="", CLOSET_CHATGPT_CLIENT_SECRET="",
                        CLOSET_CHATGPT_OWNER="", CLOSET_DATA_DIR=root):
            app = create_app()
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(30):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Test server did not start")
                    await asyncio.sleep(0.02)
                params = StdioServerParameters(command=sys.executable,
                    args=[str(Path(__file__).with_name("closet_mcp.py"))], env=bridge)
                async with httpx.AsyncClient(base_url=origin, headers={"Origin": origin},
                                             trust_env=False, follow_redirects=True) as client:
                    async with stdio_client(params) as streams, ClientSession(*streams) as session:
                        await verify(session, client)
        finally:
            server.should_exit = True
            await task


if __name__ == "__main__":
    asyncio.run(main())
