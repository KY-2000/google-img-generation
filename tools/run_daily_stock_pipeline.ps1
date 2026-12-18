<#
.SYNOPSIS
    End-to-end daily/scheduled Adobe Stock CLI pipeline for BOTH images and videos.

.DESCRIPTION
    Chains:
      1. Google Trends signal harvest (tools/fetch_google_trends.py)
      2. Topic & prompt queue planning via local `agy` (default) or `codex` (tools/plan_stock_queue.py)
      3. Production generation, QC, vision metadata, and Adobe CSV staging:
         - Image lane: run_stock_pipeline.py (--prefer-gflow / --gflow-only + NIM metadata preset)
         - Video lane: tools/generate_stock_videos.py (gflow omni-1.2-flash + ffmpeg + ffprobe + NIM metadata)

    Never clicks Adobe Stock's final Submit button.

.EXAMPLE
    # Dry-run both image and video lanes end-to-end (runs agy planner, skips paid generation):
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\run_daily_stock_pipeline.ps1 -Mode both -DryRun

.EXAMPLE
    # Plan-only (generate fresh queues into queues/incoming/ and queues/video/ without running gflow):
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\run_daily_stock_pipeline.ps1 -Mode both -PlanOnly

.EXAMPLE
    # Production daily run (4 images via gflow-only + 3 1080p videos capped at 100 credits each):
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\run_daily_stock_pipeline.ps1 `
        -Mode both -ImageCount 4 -VideoCount 3 -GflowOnly -MaxVideoCredits 100

.EXAMPLE
    # Register a daily Windows Scheduled Task at 09:00 (Interactive logon token required for agy & gflow):
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PWD\tools\run_daily_stock_pipeline.ps1`" -Mode both -ImageCount 4 -VideoCount 3 -GflowOnly -MaxVideoCredits 100" `
        -WorkingDirectory "$PWD"
    $trigger = New-ScheduledTaskTrigger -Daily -At 9:00AM
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName "AdobeStockDailyPipeline" -Action $action -Trigger $trigger -Principal $principal -Force
#>
[CmdletBinding()]
param(
    [ValidateSet("both", "image", "video")]
    [string]$Mode = "both",

    [ValidateSet("agy", "codex")]
    [string]$Planner = "agy",

    [string]$PlannerModel = "",

    [ValidateSet("auto", "inline", "file")]
    [string]$BriefMode = "auto",

    [ValidateSet("commercial_background", "seamless_pattern", "isolated_clipart", "editorial_illustration", "texture_material", "mockup_stage", "card_frame_border", "icon_set", "custom_freeform")]
    [string]$ImageType = "commercial_background",

    [int]$ImageCount = 4,

    [string]$ImageModel = "gemini-3-pro-image",

    [switch]$GflowOnly,

    [switch]$UploadDraft,

    [switch]$UploadImageDraft,

    [switch]$UploadVideoDraft,

    [string]$AdobeCdp = "http://127.0.0.1:9222",

    [int]$VideoCount = 3,

    [ValidateSet("1080p", "4k")]
    [string]$VideoScale = "1080p",

    [int]$VideoDuration = 8,

    [int]$MaxVideoCredits = 100,

    [string]$TrendsGeo = "US",

    [string]$ImageTrendsPreset = "stylized_discover_seeds",

    [string]$VideoTrendsPreset = "",

    [string]$ExtraInstructions = "",

    [switch]$SkipTrends,

    [switch]$PlanOnly,

    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$DailyRunsRoot = Join-Path $RepoRoot "output\daily_runs"
$RunDir = Join-Path $DailyRunsRoot $Stamp
New-Item -ItemType Directory -Force -Path $RunDir | Out-Null
$LogFile = Join-Path $RunDir "run.log"
$LockFile = Join-Path $DailyRunsRoot "daily_pipeline.lock"

function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] [$Level] $Message"
    Write-Host $line
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

function Resolve-PythonExe {
    $venvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) { return $venvPy }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw "Python executable not found (.venv\Scripts\python.exe or python on PATH)."
}

function Resolve-GflowExe {
    $venvGflow = Join-Path $RepoRoot ".venv\Scripts\gflow.exe"
    if (Test-Path $venvGflow) { return $venvGflow }
    $cmd = Get-Command gflow -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $uvGflow = Join-Path $env:USERPROFILE ".local\bin\gflow.exe"
    if (Test-Path $uvGflow) { return $uvGflow }
    return $null
}

function Resolve-PlannerExe {
    param([string]$Name)
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "$Name\bin\$Name.exe"),
        (Join-Path $env:LOCALAPPDATA "$Name\bin\$Name.cmd"),
        (Join-Path $env:APPDATA "npm\$Name.cmd"),
        (Join-Path $env:APPDATA "npm\$Name.exe"),
        (Join-Path $env:USERPROFILE ".local\bin\$Name.exe")
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) { return $candidate }
    }
    return $null
}

function Invoke-LoggedProcess {
    param(
        [string]$Executable,
        [string[]]$Arguments,
        [string]$Label,
        [switch]$CaptureStdout
    )
    Write-Log ("Starting {0}: {1} {2}" -f $Label, $Executable, ($Arguments -join " "))
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($CaptureStdout) {
            $stderrFile = Join-Path $RunDir ("{0}_stderr.log" -f ($Label -replace '[^A-Za-z0-9_-]', '_'))
            $stdoutLines = @(& $Executable @Arguments 2> $stderrFile)
            $exitCode = $LASTEXITCODE
            if (Test-Path $stderrFile) {
                $errContent = Get-Content -Path $stderrFile -Raw -ErrorAction SilentlyContinue
                if ($errContent) {
                    foreach ($l in ($errContent -split "`r?`n")) {
                        if ($l.Trim()) { Write-Log "[$Label][stderr] $l" }
                    }
                }
            }
            foreach ($l in $stdoutLines) {
                if ($null -ne $l -and $l.ToString().Trim()) {
                    Add-Content -Path $LogFile -Value ("[{0}][stdout] {1}" -f $Label, $l) -Encoding UTF8
                }
            }
            return [pscustomobject]@{
                ExitCode = $exitCode
                Stdout   = (($stdoutLines | ForEach-Object { $_.ToString().Trim() }) | Where-Object { $_ }) -join "`n"
            }
        } else {
            & $Executable @Arguments 2>&1 | ForEach-Object {
                $text = $_.ToString()
                Write-Host $text
                Add-Content -Path $LogFile -Value $text -Encoding UTF8
            }
            $exitCode = $LASTEXITCODE
            return [pscustomobject]@{
                ExitCode = $exitCode
                Stdout   = ""
            }
        }
    } finally {
        $ErrorActionPreference = $prevPref
    }
}

# Single-instance lock (prevents concurrent Google Flow browser/cookie collisions)
if (Test-Path $LockFile) {
    try {
        $existingLock = Get-Content -Path $LockFile -Raw | ConvertFrom-Json
        $existingPid = [int]$existingLock.pid
        if ($existingPid -gt 0 -and (Get-Process -Id $existingPid -ErrorAction SilentlyContinue)) {
            Write-Log "Another daily pipeline run is still active (PID=$existingPid, started=$($existingLock.started_at)). Exiting cleanly." "WARN"
            exit 0
        }
    } catch {
        # Stale or unreadable lockfile; overwrite below
    }
}

@{ pid = $PID; started_at = (Get-Date -Format "o"); mode = $Mode } | ConvertTo-Json | Set-Content -Path $LockFile -Encoding UTF8

$Summary = [ordered]@{
    run_stamp        = $Stamp
    started_at       = (Get-Date -Format "o")
    finished_at      = $null
    mode             = $Mode
    planner          = $Planner
    plan_only        = [bool]$PlanOnly
    dry_run          = [bool]$DryRun
    gflow_only       = [bool]$GflowOnly
    log_file            = $LogFile
    image_lane          = [ordered]@{ enabled = ($Mode -in @("both", "image")); status = "SKIPPED"; trends_path = $null; queue_path = $null; cli_usage = $null; exit_code = $null; error = $null }
    video_lane          = [ordered]@{ enabled = ($Mode -in @("both", "video")); status = "SKIPPED"; trends_path = $null; queue_path = $null; cli_usage = $null; exit_code = $null; error = $null }
    cli_usage           = $null
    cli_usage_report_md = $null
    overall_exit_code   = 0
}

function Read-LaneCliUsage {
    param([string]$UsageFile, [string]$LaneLabel)
    if (-not (Test-Path $UsageFile)) { return $null }
    try {
        $doc = Get-Content -Path $UsageFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $u = $doc.task_usage
        $models = if ($doc.models_used) { ($doc.models_used -join ",") } else { "default" }
        Write-Log (
            "[{0}][CLI USAGE] tool={1} status={2} model={3} calls={4} turns={5} tokens: in={6} cached={7} out={8} think={9} total={10} time={11}s" -f
            $LaneLabel, $doc.tool, $doc.status, $models, $u.calls, $u.num_turns,
            $u.input_tokens, $u.cached_tokens, $u.output_tokens, $u.thinking_tokens, $u.total_tokens, $u.duration_seconds
        )
        return $doc
    } catch {
        Write-Log "Failed to read CLI usage summary $UsageFile : $($_.Exception.Message)" "WARN"
        return $null
    }
}

$PythonExe = $null

try {
    $PythonExe = Resolve-PythonExe
    Write-Log "RepoRoot=$RepoRoot | Python=$PythonExe | Mode=$Mode | Planner=$Planner | PlanOnly=$PlanOnly | DryRun=$DryRun"

    # Pre-flight: verify planner CLI before spending time on Trends
    $PlannerExe = Resolve-PlannerExe -Name $Planner
    if (-not $PlannerExe) {
        throw "Planner CLI '$Planner' was not found on PATH or standard install dirs (e.g. $env:LOCALAPPDATA\agy\bin\agy.exe)."
    }
    Write-Log "Planner CLI located: $PlannerExe"

    # Pre-flight: verify gflow auth before generation runs (skip when -PlanOnly or -DryRun)
    $needsGeneration = (-not $PlanOnly) -and (-not $DryRun)
    if ($needsGeneration) {
        $GflowExe = Resolve-GflowExe
        if (-not $GflowExe) {
            throw "gflow executable not found. Install gflow-cli in .venv or PATH before running generation."
        }
        $authCheck = Invoke-LoggedProcess -Executable $GflowExe -Arguments @("auth", "status") -Label "gflow_auth_status"
        if ($authCheck.ExitCode -ne 0) {
            throw "gflow auth check failed (exit $($authCheck.ExitCode)). Refresh Flow cookies with: `"$GflowExe`" auth login --browser chrome"
        }
        Write-Log "gflow auth status OK."
    }

    # =========================================================================
    # IMAGE LANE
    # =========================================================================
    if ($Summary.image_lane.enabled) {
        Write-Log "========== IMAGE LANE START =========="
        try {
            $imageTrendsPath = $null
            if (-not $SkipTrends) {
                $trendsArgs = @("tools/fetch_google_trends.py", "--backend", "trendspyg", "--gprop", "images", "--geo", $TrendsGeo, "--skip-rss", "--skip-categories", "--include-related", "--quiet")
                if ($ImageTrendsPreset) {
                    $trendsArgs += @("--preset", $ImageTrendsPreset)
                }
                $trRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments $trendsArgs -Label "image_trends" -CaptureStdout
                if ($trRes.ExitCode -eq 0 -and $trRes.Stdout) {
                    $imageTrendsPath = ($trRes.Stdout -split "`r?`n")[-1].Trim()
                    $Summary.image_lane.trends_path = $imageTrendsPath
                    Write-Log "Image Trends saved: $imageTrendsPath"
                } else {
                    Write-Log "Fresh image Trends fetch failed (exit $($trRes.ExitCode)); planner will reuse latest cached report if available." "WARN"
                }
            }

            $imageUsagePath = Join-Path $RunDir "image_cli_usage.json"
            $planArgs = @(
                "tools/plan_stock_queue.py",
                "--kind", "image",
                "--image-type", $ImageType,
                "--count", $ImageCount.ToString(),
                "--planner", $Planner,
                "--brief-mode", $BriefMode,
                "--allow-no-trends",
                "--usage-summary-out", $imageUsagePath,
                "--no-usage-report",
                "--quiet"
            )
            if ($PlannerModel) { $planArgs += @("--planner-model", $PlannerModel) }
            if ($imageTrendsPath -and (Test-Path $imageTrendsPath)) { $planArgs += @("--trends", $imageTrendsPath) }
            if ($ExtraInstructions) { $planArgs += @("--extra-instructions", $ExtraInstructions) }

            $planRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments $planArgs -Label "image_plan" -CaptureStdout
            $Summary.image_lane.cli_usage = Read-LaneCliUsage -UsageFile $imageUsagePath -LaneLabel "image_plan"
            if ($planRes.ExitCode -ne 0 -or -not $planRes.Stdout) {
                throw "Image queue planning failed (exit $($planRes.ExitCode))."
            }
            $imageQueuePath = ($planRes.Stdout -split "`r?`n")[-1].Trim()
            $Summary.image_lane.queue_path = $imageQueuePath
            Write-Log "Planned image queue: $imageQueuePath"

            if ($PlanOnly) {
                $Summary.image_lane.status = "PLANNED_ONLY"
                $Summary.image_lane.exit_code = 0
            } else {
                $genArgs = @(
                    "run_stock_pipeline.py",
                    "--queue", $imageQueuePath,
                    "--image-model", $ImageModel,
                    "--prefer-gflow",
                    "--max-images", $ImageCount.ToString(),
                    "--metadata-provider", "nim",
                    "--metadata-model", "nim",
                    "--resume"
                )
                if ($GflowOnly) { $genArgs += "--gflow-only" }
                if ($DryRun) {
                    $genArgs += "--dry-run"
                } elseif ($UploadDraft -or $UploadImageDraft) {
                    $genArgs += @("--upload-draft", "--cdp", $AdobeCdp)
                }

                $genRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments $genArgs -Label "image_generate"
                $Summary.image_lane.exit_code = $genRes.ExitCode
                if ($genRes.ExitCode -ne 0) {
                    throw "Image pipeline exited with code $($genRes.ExitCode)."
                }
                $Summary.image_lane.status = if ($DryRun) { "DRY_RUN_OK" } else { "SUCCEEDED" }
            }
        } catch {
            $Summary.image_lane.status = "FAILED"
            $Summary.image_lane.error = $_.Exception.Message
            if ($null -eq $Summary.image_lane.exit_code -or $Summary.image_lane.exit_code -eq 0) {
                $Summary.image_lane.exit_code = 1
            }
            $Summary.overall_exit_code = 1
            Write-Log "IMAGE LANE FAILED: $($_.Exception.Message)" "ERROR"
        }
        Write-Log "========== IMAGE LANE END ($($Summary.image_lane.status)) =========="
    }

    # =========================================================================
    # VIDEO LANE
    # =========================================================================
    if ($Summary.video_lane.enabled) {
        Write-Log "========== VIDEO LANE START =========="
        try {
            $videoTrendsPath = $null
            if (-not $SkipTrends) {
                $vTrendsArgs = @(
                    "tools/fetch_google_trends.py",
                    "--video",
                    "--backend", "trendspyg",
                    "--gprop", "youtube",
                    "--geo", $TrendsGeo,
                    "--skip-rss",
                    "--quiet"
                )
                if ($VideoTrendsPreset) {
                    $vTrendsArgs += @("--preset", $VideoTrendsPreset)
                }
                $vtrRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments $vTrendsArgs -Label "video_trends" -CaptureStdout
                if ($vtrRes.ExitCode -eq 0 -and $vtrRes.Stdout) {
                    $videoTrendsPath = ($vtrRes.Stdout -split "`r?`n")[-1].Trim()
                    $Summary.video_lane.trends_path = $videoTrendsPath
                    Write-Log "Video Trends saved: $videoTrendsPath"
                } else {
                    Write-Log "Fresh video Trends fetch failed (exit $($vtrRes.ExitCode)); planner will reuse latest cached report if available." "WARN"
                }
            }

            $videoUsagePath = Join-Path $RunDir "video_cli_usage.json"
            $vPlanArgs = @(
                "tools/plan_stock_queue.py",
                "--kind", "video",
                "--count", $VideoCount.ToString(),
                "--video-scale", $VideoScale,
                "--video-duration", $VideoDuration.ToString(),
                "--planner", $Planner,
                "--brief-mode", $BriefMode,
                "--allow-no-trends",
                "--usage-summary-out", $videoUsagePath,
                "--no-usage-report",
                "--quiet"
            )
            if ($PlannerModel) { $vPlanArgs += @("--planner-model", $PlannerModel) }
            if ($videoTrendsPath -and (Test-Path $videoTrendsPath)) { $vPlanArgs += @("--trends", $videoTrendsPath) }
            if ($ExtraInstructions) { $vPlanArgs += @("--extra-instructions", $ExtraInstructions) }

            $vPlanRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments $vPlanArgs -Label "video_plan" -CaptureStdout
            $Summary.video_lane.cli_usage = Read-LaneCliUsage -UsageFile $videoUsagePath -LaneLabel "video_plan"
            if ($vPlanRes.ExitCode -ne 0 -or -not $vPlanRes.Stdout) {
                throw "Video queue planning failed (exit $($vPlanRes.ExitCode))."
            }
            $videoQueuePath = ($vPlanRes.Stdout -split "`r?`n")[-1].Trim()
            $Summary.video_lane.queue_path = $videoQueuePath
            Write-Log "Planned video queue: $videoQueuePath"

            if ($PlanOnly) {
                $Summary.video_lane.status = "PLANNED_ONLY"
                $Summary.video_lane.exit_code = 0
            } else {
                $vGenArgs = @(
                    "tools/generate_stock_videos.py",
                    "--queue", $videoQueuePath,
                    "--scale", $VideoScale,
                    "--max-credits", $MaxVideoCredits.ToString(),
                    "--auto-fix-fps",
                    "--resume"
                )
                if ($DryRun) {
                    $vGenArgs += "--dry-run"
                } elseif ($UploadDraft -or $UploadVideoDraft) {
                    $vGenArgs += @("--upload-draft", "--cdp", $AdobeCdp)
                }

                $vGenRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments $vGenArgs -Label "video_generate"
                $Summary.video_lane.exit_code = $vGenRes.ExitCode
                if ($vGenRes.ExitCode -ne 0) {
                    throw "Video pipeline exited with code $($vGenRes.ExitCode)."
                }
                $Summary.video_lane.status = if ($DryRun) { "DRY_RUN_OK" } else { "SUCCEEDED" }
            }
        } catch {
            $Summary.video_lane.status = "FAILED"
            $Summary.video_lane.error = $_.Exception.Message
            if ($null -eq $Summary.video_lane.exit_code -or $Summary.video_lane.exit_code -eq 0) {
                $Summary.video_lane.exit_code = 1
            }
            $Summary.overall_exit_code = 1
            Write-Log "VIDEO LANE FAILED: $($_.Exception.Message)" "ERROR"
        }
        Write-Log "========== VIDEO LANE END ($($Summary.video_lane.status)) =========="
    }
} catch {
    $Summary.overall_exit_code = 1
    Write-Log "FATAL: $($_.Exception.Message)" "ERROR"
} finally {
    $laneUsageDocs = @()
    if ($null -ne $Summary.image_lane.cli_usage) { $laneUsageDocs += $Summary.image_lane.cli_usage }
    if ($null -ne $Summary.video_lane.cli_usage) { $laneUsageDocs += $Summary.video_lane.cli_usage }
    if ($laneUsageDocs.Count -gt 0) {
        $runCalls = 0; $runTurns = 0; $runIn = 0; $runCached = 0; $runOut = 0; $runThink = 0; $runTotal = 0; $runDur = 0.0
        foreach ($doc in $laneUsageDocs) {
            $u = $doc.task_usage
            $runCalls += [int]$u.calls
            $runTurns += [int]$u.num_turns
            $runIn += [int]$u.input_tokens
            $runCached += [int]$u.cached_tokens
            $runOut += [int]$u.output_tokens
            $runThink += [int]$u.thinking_tokens
            $runTotal += [int]$u.total_tokens
            $runDur += [double]$u.duration_seconds
        }
        $latestDoc = $laneUsageDocs[-1]
        $Summary.cli_usage = [ordered]@{
            planner            = $Planner
            run_calls          = $runCalls
            run_turns          = $runTurns
            run_input_tokens   = $runIn
            run_cached_tokens  = $runCached
            run_output_tokens  = $runOut
            run_thinking_tokens = $runThink
            run_total_tokens   = $runTotal
            run_duration_seconds = [math]::Round($runDur, 3)
            today_totals       = $latestDoc.today_totals
            last_7d_totals     = $latestDoc.last_7d_totals
            codex_rate_limits  = $latestDoc.codex_rate_limits
            warnings           = @($latestDoc.warnings)
            ledger_path        = $latestDoc.ledger_path
        }
        Write-Log "========== CLI USAGE REPORT ($Planner) =========="
        Write-Log ("This Run : calls={0} turns={1} | in={2} (cached={3}) out={4} think={5} total={6} | time={7}s" -f $runCalls, $runTurns, $runIn, $runCached, $runOut, $runThink, $runTotal, [math]::Round($runDur, 1))
        if ($null -ne $latestDoc.today_totals) {
            $agyT = $latestDoc.today_totals.agy
            $cdxT = $latestDoc.today_totals.codex
            Write-Log ("Today    : agy={0} tok ({1} calls) | codex={2} tok ({3} calls)" -f $agyT.total_tokens, $agyT.calls, $cdxT.total_tokens, $cdxT.calls)
        }
        if ($null -ne $latestDoc.last_7d_totals) {
            $agyW = $latestDoc.last_7d_totals.agy
            $cdxW = $latestDoc.last_7d_totals.codex
            Write-Log ("Last 7d  : agy={0} tok ({1} calls) | codex={2} tok ({3} calls)" -f $agyW.total_tokens, $agyW.calls, $cdxW.total_tokens, $cdxW.calls)
        }
        foreach ($w in @($latestDoc.warnings)) {
            if ($w) { Write-Log "Alert    : $w" "WARN" }
        }
        Write-Log "================================================"
    }
    if ($PythonExe -and (Test-Path (Join-Path $RepoRoot "tools\cli_usage_report.py"))) {
        $usageMdPath = Join-Path $RunDir "cli_usage_report.md"
        $repRes = Invoke-LoggedProcess -Executable $PythonExe -Arguments @("tools/cli_usage_report.py", "--scope", "all", "--markdown", "--out", $usageMdPath, "--quiet") -Label "cli_usage_report" -CaptureStdout
        if ($repRes.ExitCode -eq 0 -and (Test-Path $usageMdPath)) {
            $Summary.cli_usage_report_md = $usageMdPath
            Write-Log "CLI usage Markdown report saved: $usageMdPath"
        }
    }
    $Summary.finished_at = (Get-Date -Format "o")
    $SummaryPath = Join-Path $RunDir "summary.json"
    $Summary | ConvertTo-Json -Depth 8 | Set-Content -Path $SummaryPath -Encoding UTF8
    Write-Log "Summary written to: $SummaryPath"
    if (Test-Path $LockFile) {
        Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
    }
}

exit $Summary.overall_exit_code
