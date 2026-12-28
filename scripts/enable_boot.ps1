# Run as administrator under the Windows account that owns Ubuntu-22.04.
$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1)
$action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\start_containers.ps1`""
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U
Register-ScheduledTask -TaskName Uniformity-Boot -Action $action -Settings $settings -Trigger (New-ScheduledTaskTrigger -AtStartup) -Principal $principal
