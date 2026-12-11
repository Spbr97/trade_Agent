param(
    [switch]$Apply
)

# Laptop task: fetch NSE's results calendar here and load it into the server's store
# (deploy/laptop/push_results.py). Needed while NSE blocks the server (since 2026-12-03).

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$taskName = 'tradedesk-push-results'
$uv = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
$arguments = 'run --no-sync python deploy\laptop\push_results.py'
if (-not (Test-Path -LiteralPath $uv)) { throw "uv is missing: $uv" }

$weekdays = @('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday')
$triggers = @(
    (New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek $weekdays -At '07:40'),
    (New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek $weekdays -At '17:00')
)
Write-Host "${taskName}: weekdays 07:40 and 17:00 IST - $uv $arguments"
Write-Host 'Fetches NSE board-meeting dates on this laptop and loads them into the server store.'
if (-not $Apply) {
    Write-Host 'Preview only. Re-run with -Apply to register or replace the task.'
    return
}

$action = New-ScheduledTaskAction -Execute $uv -Argument $arguments -WorkingDirectory $repoRoot
$settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew `
    -RunOnlyIfNetworkAvailable `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers -Settings $settings `
    -Description 'Push NSE results dates from the laptop to the server; never places orders.' -Force | Out-Null
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
if ([string]$task.State -eq 'Disabled') { throw "$taskName was registered disabled" }
if ($task.Actions[0].Arguments -ne $arguments) { throw "$taskName action verification failed" }
Write-Host "Registered and verified $taskName."
