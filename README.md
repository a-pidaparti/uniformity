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

## Read-only inventory

Set a unique random CLOSET_QUERY_TOKEN in .venv/compose.env for the main wardrobe.
The endpoint is disabled without a token. For a ChatGPT Action, import
[closet-api.yaml](closet-api.yaml), replace the server URL with an HTTPS endpoint
reachable by ChatGPT, and set API key authentication to Bearer with that token.
The private Tailnet address needs a reachable gateway for this connection.
Use separate tokens per wardrobe. The token grants access to the whole active
inventory. Ask “Which black jackets do I own?” after adding a black jacket.
Use next_offset to request another page. Pending and archived items are excluded.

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
