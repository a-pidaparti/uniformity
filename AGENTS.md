# Uniformity

Before implementing a change, follow the [development guide](docs/agent-development.md)
for scope, data isolation, verification and handoff.

## Restart and verification

Restart the app after each feature or fix. When the user requests several changes as one batch, restart once after the batch is complete.

From the repository root in Ubuntu-22.04 under WSL, rebuild and restart both wardrobes with

    docker compose --env-file .venv/compose.env up -d --build --no-deps closet test

Verify both services are healthy and check the changed behavior before reporting completion. Report any restart or verification failure.

## Pull request review

Include a screenshot in every pull request showing the changed behavior.
For API changes, capture an actual request and result or a test report.
Use synthetic data only. Check the screenshot for private details, tokens and
local paths before uploading. Link it inline and explain what to verify.
