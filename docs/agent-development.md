# Agent-driven development in Uniformity

Start with the change someone should see in their wardrobe. Decide how to
reproduce it, which existing behavior must survive, and how to verify both.
Keep that example through implementation, review and handoff.

## Before editing

- Read the relevant [README](../README.md) section, current code and tests.
  Check whether a design is still a proposal. Confirm any discrepancy against
  the running app before treating it as a requirement.
- Check the branch, working tree and any linked issue or PR for overlapping
  work. Use the requested base or fetch the current integration branch for
  new work. Isolate concurrent edits in a separate worktree. Preserve local
  changes and coordinate edits to shared files and migration numbers.
- Keep one outcome per issue when using GitHub. For a batch, identify each
  outcome, its owner and dependencies. Continue independent work when one
  item blocks. A progress question calls for an update while work continues.

## Follow the change through the app

Reproduce a bug with the smallest synthetic example that fails. Trace the
first incorrect value through the request, transaction and rendered result.
If repeated fixes fail, test the assumption they share before trying again.
For recurring mistakes, put the rule in a shared implementation, constraint
or regression test that fails on the original example.

For example, give a jacket two clean copies and mark one dirty. After a
reload, expect one clean and one dirty. The jacket should match both laundry
filters and remain eligible for an outfit. A fresh inventory query should
report two owned and one clean. Mark the last copy dirty and check that the
jacket is still owned and disappears from the outfit picker.

- Keep count and availability rules in [the models](../closet/models.py).
  Trace callers through [the routes](../closet/app.py), templates, API and
  worker inputs. Reuse existing template macros and controls.
- Enforce authorization and input checks on the server. Use the existing
  [write transaction](../closet/storage.py) for read-modify-write operations.
  On a stale revision or uncertain response, reread state before retrying.
  A second laundry submission can mark another copy dirty.
- For background work, trace submission, completion, failure and cleanup.
  Check what happens if a draft changes or disappears while a job runs.
  Treat garment text and model output as untrusted data.

## Choose checks for the affected behavior

Use [local setup](../README.md#start-locally) with Python 3.12 and the
development requirements. For a disposable browser session, choose a free
loopback port and match the public origin to it. From the repository root run

```sh
(
  wardrobe_dir=$(mktemp -d) || exit 1
  echo "Disposable wardrobe at $wardrobe_dir"
  export CLOSET_DATA_DIR="$wardrobe_dir"
  export CLOSET_PUBLIC_ORIGIN=http://127.0.0.1:8180
  export CLOSET_TAILSCALE_USER='' CLOSET_QUERY_TOKEN='' CLOSET_CODEX_QUEUE=''
  python -m uvicorn closet.app:create_app --factory --host 127.0.0.1 --port 8180
)
```

Open `http://127.0.0.1:8180`. Stop the server before removing the printed
directory. This session disables inventory API access. For authenticated
reads, set a fresh temporary `CLOSET_QUERY_TOKEN` before starting the app.
The [stdio bridge](../scripts/closet_mcp.py) connects to loopback port 8080.
For bridge tests, use an isolated environment with that port free, replace
both instances of 8180 above with 8080, and start the bridge with the same
temporary token and `CLOSET_HOST=127.0.0.1`.

Use synthetic records and images. The regular and test Compose services have
persistent volumes and share a desktop queue. An empty queue setting above
allows direct Codex CLI calls. Photo and outfit actions can still use the
signed-in subscription. Keep private data, credentials and job files out of
commits, logs and review evidence.

Run focused tests during development and `python -m unittest discover -s tests`
for application changes. Exercise each affected path in the running app.

| Change | What to verify |
| --- | --- |
| UI | Complete the task at phone and desktop widths. Check keyboard focus, empty and error states, recovery and the saved result after reload. |
| SQLite | Add a new Alembic revision and preserve applied migrations. Test fresh startup and an upgrade from an older synthetic wardrobe. Check counts, photo and outfit references, and foreign keys using the [migration test](../tests/test_laundry_inventory.py) as a pattern. |
| Inventory API or MCP | Compare [OpenAPI](../closet-api.yaml) with actual responses. Check missing or invalid credentials, private field exclusion, filters and pagination. Run `python -m unittest discover -s tests -p test_laundry_inventory.py`. For bridge changes, also exercise `searchCloset` over stdio against a disposable wardrobe and verify counts after a write. |
| Photos or suggestions | With authorized access, exercise the affected action through the UI and actual worker. Check review, save or discard, and failure recovery. Record which path ran, including any simulated responses. |
| Documentation only | Check links, commands and examples against the checkout. A prose edit needs no wardrobe restart. |

## Review and hand off

Review the final diff for regressions, data exposure and unnecessary changes.
Rerun affected checks after fixes or integration changes. Update the README
or API description when a user-visible rule or setup step changes.

Follow [restart and PR requirements](../AGENTS.md). After a restart, check
`docker compose --env-file .venv/compose.env ps closet test` for two healthy
services and verify the changed flow with synthetic data. Report local
results, merge status and what actually ran on the host separately.

Link the relevant issue and summarize the user impact in the PR. For visual changes,
capture the same view before and after. Add a continuous recording when the
order of interactions matters. Inspect all evidence before sharing. Confirm
important writes independently by reopening the record or querying it again.

Keep GitHub writes and merges within the requested scope. Before an authorized
merge, check required results against the final revision. Stop temporary
servers and remove only disposable resources you created once work is saved.
Report the revision tested, observed outcome, outstanding checks and any
blocker or handoff owner.

## Where these practices come from

- **agent-workflows** (`a867f2e`) contributes outcome tracking, debugging, review, visual evidence and cleanup. The request can carry the scope for local work.
- **mcintosh-kit** (`0f7d04dfb`) contributes a single implementation for each domain rule, downstream checks and migration compatibility. Uniformity uses Python, Alembic and its existing templates.
- **mercury** (`c34cf6d0d8`) contributes isolated validation, testing through the user interface and tying evidence to the tested revision. Uniformity uses a disposable wardrobe locally and Compose on Homebase.
