# Uniformity

Restart the app after each feature or fix. When the user requests several changes as one batch, restart once after the batch is complete.

From the repository root in Ubuntu-22.04 under WSL, rebuild and restart both wardrobes with

    docker compose --env-file .venv/compose.env up -d --build --no-deps closet test

Verify both services are healthy and check the changed behavior before reporting completion. Report any restart or verification failure.