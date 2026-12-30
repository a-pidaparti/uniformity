# Closet

Private, single-user web app for a locally stored wardrobe. This build includes
inventory, photos, manual rotation and crop, laundry status, and saved outfits.
Inventory entries support searchable sizes and a quantity for identical garments.
Use Overlayers for overshirts, hoodies and quarter-zips, and Underlayers for
basic tees or undershirts worn beneath another top. Outfits can pair a shirt
with either layer or put an overlayer directly over an underlayer.
Search by name, tag, context (such as Gym or Lounge), brand, size or color.
Choose Clean to limit results to items with at least one clean copy.
For multiple copies, the number on the photo shows how many are clean. Mark
one copy dirty at a time. **Wash all dirty clothes** clears the entire active
wardrobe’s laundry, including items hidden by filters. Archived items stay unchanged.
Mixed items appear in both filters and remain available for outfits.
Increasing quantity adds clean copies. Decreasing it removes clean copies first.
New photos, including pasted images and replacements, go to the signed-in Codex
CLI to identify the garment and generate a square catalog image on neutral gray.
Check the preview against the original before saving. Only the generated image
and thumbnail are stored in the wardrobe. The same Codex job returns item details
from the original photo. Uncheck suggestions for manual entry. Bulk photos appear
for review as they finish. You can approve one while the next is processing.
Outfit suggestions, item details and photo adjustments use the desktop Codex CLI with
GPT-6 Luna at low reasoning effort. The outfit action sends clean item details,
pinned pieces and optional wearing context. The photo action sends a resized copy of the selected
image. Review suggestions before saving. These actions use the signed-in ChatGPT
account and consume plan limits.

Bulk add uploads one garment per image. Review holds pending photos until
approval. Use the outfit builder to add optional wearing context and check
the local forecast from Open-Meteo. The forecast and context are temporary.

## Laundry and closet audits

Migration 0009 adds the missing audit column on early layer installations.
Migration 0007 treats old dirty stacks as fully dirty. It leaves every old
wear date unknown. For internal audits, query `item.last_dirty_at` (UTC ISO
8601, nullable). Only a successful move to dirty updates it. For example,

```sql
SELECT id, name, last_dirty_at FROM item
WHERE archived_at IS NULL ORDER BY last_dirty_at, id;
```

[Travel closets](docs/travel-closets.md) describes the proposed packing workflow.

## Read-only inventory

Set a different random `CLOSET_QUERY_TOKEN` per wardrobe in its private
environment and restart the app. Generate one locally with
`python -c 'import secrets; print(secrets.token_urlsafe(32))'`.
The Compose setup reads the main wardrobe token from `.venv/compose.env`
and leaves queries disabled on the test service. Blank or missing tokens
disable the endpoint. Rotate a token by changing it and restarting both the
wardrobe and any bridge using it.

`GET /api/closet` requires `Authorization: Bearer <wardrobe token>`.
The token authorizes one whole single-user database. A conflicting forwarded
Tailnet login is rejected. The request cannot select another account. Only
active items are returned, including dirty ones. Drafts, notes, photos and
audit timestamps stay private. See [the OpenAPI schema](closet-api.yaml).
Omit filters to list everything. Combine case-insensitive substring filters
`name`, `category`, `color` and `q` (name, subtype, brand, tags, color, size or context). For example,
`/api/closet?q=jacket&color=black&limit=30`. Repeat with the returned
`next_offset` as `offset` until null. An empty page has `items: []`.

### Connect a private ChatGPT plugin

The optional [stdio bridge](scripts/closet_mcp.py) exposes one read-only MCP
tool, `searchCloset`. It reads the main wardrobe's host and token from
`.venv/compose.env` or environment overrides and only contacts loopback
port 8080 by default. Its tool schema is available through MCP `tools/list`.

To verify the connection locally before configuring a tunnel, install the development
requirements and run `python -m scripts.check_closet_mcp` from the repository root.
This check runs the real bridge over stdio against an isolated, temporary HTTP server
and database. It never loads the deployed token or connects to the live wardrobe.
It prints the results before and after adding, wearing and archiving a synthetic jacket.

1. On the WSL host, install the bridge in a separate environment with
   `python3 -m venv .venv/bridge` and
   `.venv/bridge/bin/pip install -r requirements-mcp.txt`.
2. Follow [Secure MCP Tunnel setup](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
   for an owner-only tunnel. Supply the absolute paths to the interpreter and
   script as the stdio command, e.g.
   `--mcp-command "/path/to/uniformity/.venv/bridge/bin/python /path/to/uniformity/scripts/closet_mcp.py"`.
   Keep the tunnel client running. Its runtime key is separate from the
   wardrobe token. Keep both secrets out of chat and the tool schema.
3. In ChatGPT Plugins choose **Add custom MCP server**, then **Tunnel**,
   select that tunnel and install privately. The bridge authenticates to
   Uniformity on the owner's behalf. Anyone who can invoke the bridge can
   read this wardrobe. Use this only with owner-exclusive access to the
   tunnel and plugin. Shared workspaces require a separate user-authenticating
   gateway. Do not expose the app or its forms to the public internet.
4. In a connected chat ask “Which black jackets do I own?” Inspect the
   `searchCloset` call for `q=jacket` and `color=black`. Add a black jacket
   with a unique name, ask for a fresh lookup and check its name and count.
   Mark one copy dirty and repeat to confirm the clean count changes.
   Archive the test garment and verify it disappears on the next call.

For an existing private GPT Action that still supports editing, import the
OpenAPI file with the server URL set to your HTTPS gateway. Forward only
`GET /api/closet` with the configured backend Host and Bearer authorization.
Choose API key authentication with Bearer and enter the wardrobe token in
the authentication settings.

## Optional ChatGPT sign-in

The default deployment keeps Tailnet access unchanged. When enabled, the main
wardrobe also requires **Continue with ChatGPT**. This is a single-owner login.
The test service remains separate. The browser session cannot call the inventory
API without its separate bearer token. Signing in never changes the desktop
worker's account, grants model permissions or starts an image job.

1. Obtain an [approved web client](https://developers.openai.com/siwc/website)
   and register the exact HTTPS callback, for example
   `https://closet.example.org/auth/openai/callback`. Keep the Tailnet owner
   check and trusted proxy in place. The proxy must preserve the public Host,
   supply the verified Tailnet identity and exclude callback query strings
   from logs. Run Uvicorn with `--no-access-log`, as in the Docker image.
2. In private server configuration set `CLOSET_PUBLIC_ORIGIN` to the matching
   HTTPS origin without a path and `CLOSET_CHATGPT_CLIENT_ID` to the registered
   client ID. For a confidential client using `client_secret_basic`, supply
   `CLOSET_CHATGPT_CLIENT_SECRET` through a private environment override. Leave
   it unset for a public client. Keep credentials out of synced folders.
3. Start with `CLOSET_CHATGPT_OWNER` unset. Restart the service and sign in
   personally from the approved Tailnet account. The setup page displays the
   verified client ID and subject joined by a colon. **The wardrobe stays locked.**
   Only the server administrator can approve the link by setting
   `CLOSET_CHATGPT_OWNER` to this exact value and restarting. Never use an email
   or a value supplied by someone else. Keep this identifier private.
4. Sign in again. Check for **ChatGPT connected**, then sign out and verify that
   opening a protected page returns to sign-in. A different account must be denied.

The app requests identity scopes only. It discards provider tokens after checking
the ID token. The one-time browser transaction lasts five minutes. The local
session lasts eight hours or until sign-out or restart. Run one Uvicorn worker.
Sign-out ends the wardrobe session only. To revoke access immediately, clear
the owner binding and restart with the client ID still set. To return to
Tailnet-only access, remove all three `CLOSET_CHATGPT_*` settings and restart.

## Homebase containers

Docker Compose on Ubuntu-22.04 under WSL runs both wardrobes. The Windows
Uniformity-Containers and Uniformity-Codex tasks start at sign-in. Docker
restarts both containers when its daemon starts. To enable pre-sign-in WSL
startup, run scripts/enable_boot.ps1 as the desktop account in an elevated
PowerShell session. The Codex worker uses the signed-in desktop account.

The regular and test inventories live in the Docker volumes
uniformity_wardrobe and uniformity_test-wardrobe. The old Windows folders
are snapshots from the migration. Back up the volumes with the containers
stopped. From the project directory in WSL, rebuild and restart with

```sh
docker compose --env-file .venv/compose.env up -d --build
```

The local environment file defines CLOSET_HOST and CLOSET_TAILSCALE_USER.
Tailscale Serve forwards the private HTTP ports 8080 and 8081 to loopback.
The Windows worker exchanges jobs through .venv/queue.

## Start locally

Requires Python 3.12. Run these from the project directory on the dev server.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn closet.app:create_app --factory --host 127.0.0.1 --port 8080
```

Open http://127.0.0.1:8080. The app applies its SQLite migrations on startup
and writes data to `data/` by default. Set `CLOSET_DATA_DIR` to an absolute,
persistent local path for your install. Use both the database and the media
directory when backing up. For this build, stop the app during the copy and
verify restoration into a separate directory before relying on the backup.

Run the tests in a development environment with

```sh
pip install -r requirements-dev.txt
python -m unittest discover -s tests
```

## Use your tailnet

Keep the app bound to loopback. Run Tailscale Serve on a host that can reach that
listener through its own loopback. In a Windows and WSL setup, verify the proxy
can reach the backend and the backend remains unreachable from the LAN.

Set `CLOSET_PUBLIC_ORIGIN` to the actual Serve HTTPS URL with no trailing path,
and `CLOSET_TAILSCALE_USER` to your exact Tailscale login name. Configure the
tailnet access rule for that identity. The app checks the forwarded identity,
Host, and request Origin. This setup assumes the host and local accounts are
trusted because local processes can reach the loopback listener directly.

```sh
tailscale serve --bg http://127.0.0.1:8080
tailscale serve status
```

Test from your phone on Tailscale and confirm that a different user or a phone
outside the tailnet cannot access the app. Use a service manager for a normal
installation and verify restart after reboot. The deployment settings depend
on where Tailscale and the app run on the dev server.

## Check your subscription

Install the official Codex CLI under the intended worker account and sign in to
ChatGPT under that account. Check that `codex login status` shows ChatGPT
authentication and that there are no API credentials configured for this pilot.
Run:

```sh
python scripts/check_subscription.py
```

This invokes two Codex runs using synthetic inputs. The check uses subscription
limits and makes no closet data available to the CLI. The result indicates whether
the environment can return a structured outfit and visually analyze a tilted
photo. Passing this pilot does not establish performance on all clothing
photographs.
