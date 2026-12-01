<#
.SYNOPSIS
    Install, inspect, trigger, or uninstall the Windows Task Scheduler job for the daily Adobe Stock pipeline.

.DESCRIPTION
    Registers a Windows Scheduled Task running tools\run_daily_stock_pipeline.ps1 every day at 05:00 local time
    (UTC+8) under the current interactive user session so `agy`, `gflow`, and Microsoft Edge CDP reuse your
    existing credentials without sandbox/network restrictions.

    Default pipeline config:
      - Mode: both (4 images + 3 videos)
      - Planner: agy
      - Image generation: -GflowOnly (zero Vertex AI API spend)
      - Video generation: 1080p, -MaxVideoCredits 100
      - Upload: -UploadDraft (auto-launches Edge CDP 9222 if closed, saves Adobe drafts, NEVER clicks Submit)

.EXAMPLE
    # Install / update the daily 05:00 task:
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1

.EXAMPLE
    # Check task status & next run time:
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1 -Status

.EXAMPLE
    # Trigger the registered task immediately (as if 05:00 arrived):
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1 -RunNow

.EXAMPLE
    # Remove the scheduled task:
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$TaskName = "AdobeStockDailyPipeline",

    [string]$Time = "05:00",

    [ValidateSet("both", "image", "video")]
    [string]$Mode = "both",

    [ValidateSet("agy", "codex")]
    [string]$Planner = "agy",

    [int]$ImageCount = 4,

    [int]$VideoCount = 3,

    [ValidateSet("1080p", "4k")]
    [string]$VideoScale = "1080p",

    [int]$MaxVideoCredits = 100,

    [bool]$GflowOnly = $true,

    [bool]$UploadDraft = $true,

    [switch]$PlanOnly,

    [switch]$WakeToRun,

    [switch]$Status,

    [switch]$RunNow,

    [switch]$Uninstall
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RunnerScript = Join-Path $RepoRoot "tools\run_daily_stock_pipeline.ps1"
if (-not (Test-Path $RunnerScript)) {
    throw "Runner script not found: $RunnerScript"
}

if ($Uninstall) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'." -ForegroundColor Green
    } else {
        Write-Host "Scheduled task '$TaskName' does not exist." -ForegroundColor Yellow
    }
    exit 0
}

if ($Status) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        Write-Host "Scheduled task '$TaskName' is NOT installed." -ForegroundColor Yellow
        exit 1
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "TaskName      : $($task.TaskName)"
    Write-Host "State         : $($task.State)"
    Write-Host "NextRunTime   : $($info.NextRunTime)"
    Write-Host "LastRunTime   : $($info.LastRunTime)"
    Write-Host "LastTaskResult: $($info.LastTaskResult)"
    Write-Host "Arguments     : $($task.Actions[0].Arguments)"
    exit 0
}

if ($RunNow) {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        throw "Scheduled task '$TaskName' is not installed. Run tools\install_daily_schedule.ps1 first."
    }
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Triggered '$TaskName'. Logs will appear under: $RepoRoot\output\daily_runs\" -ForegroundColor Green
    exit 0
}

# Build runner argument string
$argParts = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-WindowStyle", "Minimized",
    "-File", "`"$RunnerScript`"",
    "-Mode", $Mode,
    "-Planner", $Planner,
    "-ImageCount", $ImageCount.ToString(),
    "-VideoCount", $VideoCount.ToString(),
    "-VideoScale", $VideoScale,
    "-MaxVideoCredits", $MaxVideoCredits.ToString()
)
if ($GflowOnly) { $argParts += "-GflowOnly" }
if ($PlanOnly) {
    $argParts += "-PlanOnly"
} elseif ($UploadDraft) {
    $argParts += "-UploadDraft"
}
$argumentString = $argParts -join " "

$parsedTime = [datetime]::ParseExact($Time, "HH:mm", [System.Globalization.CultureInfo]::InvariantCulture)
$trigger = New-ScheduledTaskTrigger -Daily -At $parsedTime
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument $argumentString `
    -WorkingDirectory $RepoRoot

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal `
    -UserId $currentUser `
    -LogonType Interactive `
    -RunLevel Limited

$settingsParams = @{
    AllowStartIfOnBatteries    = $true
    DontStopIfGoingOnBatteries = $true
    StartWhenAvailable         = $true
    ExecutionTimeLimit         = (New-TimeSpan -Hours 4)
    MultipleInstances          = "IgnoreNew"
}
if ($WakeToRun) {
    $settingsParams["WakeToRun"] = $true
}
$settings = New-ScheduledTaskSettingsSet @settingsParams

$description = (
    "Daily Adobe Stock CLI pipeline ($Time local): Trends -> agy queue planner -> " +
    "$ImageCount images + $VideoCount videos ($VideoScale) -> Adobe draft upload (never clicks final Submit)."
)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description $description `
    -Force | Out-Null

$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Host ""
Write-Host "Installed Windows Scheduled Task successfully:" -ForegroundColor Green
Write-Host "  TaskName    : $TaskName"
Write-Host "  User        : $currentUser (Interactive)"
Write-Host "  Schedule    : Daily at $Time (local time)"
Write-Host "  NextRunTime : $($info.NextRunTime)"
Write-Host "  Command     : powershell.exe $argumentString"
Write-Host "  Logs Dir    : $RepoRoot\output\daily_runs\"
Write-Host ""
Write-Host "Useful commands:"
Write-Host "  Check status : powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1 -Status"
Write-Host "  Run now      : powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1 -RunNow"
Write-Host "  Uninstall    : powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_daily_schedule.ps1 -Uninstall"
