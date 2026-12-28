# Closet

Private, single-user web app for a locally stored wardrobe. This build includes
inventory, photos, manual rotation and crop, laundry status, and saved outfits.
The inventory supports searchable size labels and the interface uses dark mode.
On Add item, paste or upload a photo to prefill garment details. Automatic
analysis sends a resized copy to Codex. Uncheck automatic suggestions before
choosing a photo for manual entry. Review the highlighted fields before saving.
Outfit suggestions, item details and photo adjustments use the desktop Codex CLI with
GPT-6 Luna at low reasoning effort. The outfit action sends clean item details,
the outfit name and notes. The photo action sends a resized copy of the selected
image. Review suggestions before saving. Both actions use the signed-in ChatGPT
account and consume plan limits.

On Homebase, the Uniformity scheduled task runs scripts/start_windows.py at
Windows sign-in. Tailscale Serve forwards the private HTTP address
http://homebase.taild38770.ts.net:8080 to the loopback listener. The desktop
launcher writes startup logs to .venv/host.log.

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
