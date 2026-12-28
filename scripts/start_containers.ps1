$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$wsl = "$env:WINDIR\System32\wsl.exe"
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    & $wsl -d Ubuntu-22.04 --cd $root -- docker compose --env-file .venv/compose.env up -d --no-build
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 3
}
if ($LASTEXITCODE -ne 0) { throw 'Uniformity containers failed to start' }
& $wsl -d Ubuntu-22.04 --exec /bin/sleep infinity
throw 'WSL stopped'
