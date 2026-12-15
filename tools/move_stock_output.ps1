[CmdletBinding()]
param(
    [string]$Destination = 'H:\StockAssets\google-img-generation\output',
    [string]$ProjectRoot,
    [string]$SkipGeneratorScratch,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}
$project = (Get-Item -LiteralPath $ProjectRoot -Force).FullName
$source = Join-Path $project 'output'
$backup = Join-Path $project 'output-before-stock-migration'
$destinationPath = [IO.Path]::GetFullPath($Destination).TrimEnd('\')
$drive = [IO.Path]::GetPathRoot($destinationPath)
$comparison = [StringComparison]::OrdinalIgnoreCase

if ($drive -notmatch '^[A-Za-z]:\\$' -or -not (Test-Path -LiteralPath $drive -PathType Container)) {
    throw "The destination drive is unavailable or is not a local drive: $drive"
}
if ($destinationPath.Equals($drive.TrimEnd('\'), $comparison)) {
    throw 'Choose a dedicated output folder inside the destination drive.'
}
foreach ($path in @($source, $backup)) {
    if ($destinationPath.Equals($path, $comparison) -or
        $destinationPath.StartsWith("$path\", $comparison) -or
        $path.StartsWith("$destinationPath\", $comparison)) {
        throw "The destination overlaps a source or backup folder: $path"
    }
}

$sourceItem = Get-Item -LiteralPath $source -Force
if ($sourceItem.LinkType -eq 'Junction' -and $sourceItem.Target -eq $destinationPath) {
    Write-Output "Output already points to $destinationPath"
    return
}
if (-not $sourceItem.PSIsContainer -or ($sourceItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "Output must be a regular directory: $source"
}
if (Test-Path -LiteralPath $backup) {
    throw "An earlier backup already exists. Inspect it before retrying: $backup"
}
if (Test-Path -LiteralPath $destinationPath) {
    $target = Get-Item -LiteralPath $destinationPath -Force
    if (-not $target.PSIsContainer -or ($target.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        (Get-ChildItem -LiteralPath $destinationPath -Force | Select-Object -First 1)) {
        throw "Use a new or empty destination folder: $destinationPath"
    }
}

$copyFlags = @('/E', '/SJ', '/SL', '/COPY:DAT', '/DCOPY:DAT', '/R:0', '/W:0', '/NFL', '/NDL', '/NP')
if ($SkipGeneratorScratch) {
    if ($SkipGeneratorScratch -notmatch '^assets[\\/]AST[0-9]+[\\/]local-[a-z0-9_]+$') {
        throw 'Specify a generator scratch directory relative to output, for example assets\AST123456\local-example.'
    }
    $scratch = Join-Path $source $SkipGeneratorScratch
    $original = Join-Path (Split-Path -Parent $scratch) 'original.png'
    if (-not (Test-Path -LiteralPath $original -PathType Leaf)) {
        throw "Cannot exclude scratch without a saved original: $original"
    }
    $copyFlags += @('/XD', $scratch)
    Write-Output "Scratch retained only in the C: backup: $scratch"
}
if (-not $Apply) {
    & robocopy.exe $source $destinationPath @copyFlags /L
    if ($LASTEXITCODE -ge 8) { throw "Robocopy preview failed (exit $LASTEXITCODE)." }
    Write-Output "Preview only. Close Batch Manager and stop all jobs before running with -Apply."
    return
}

$lockPath = Join-Path $source 'stock_manager\manager.lock'
if (Test-Path -LiteralPath $lockPath) {
    $lock = [IO.File]::Open($lockPath, 'Open', 'ReadWrite', 'ReadWrite')
    try {
        $lock.Lock(0, 1)
        $lock.Unlock(0, 1)
    }
    catch {
        throw 'Batch Manager is running a task. Stop it and close the app before migrating.'
    }
    finally {
        $lock.Dispose()
    }
}

# Create the junction before moving the source so unsupported volumes fail safely.
[IO.Directory]::CreateDirectory($destinationPath) | Out-Null
$probe = Join-Path $project ('.stock-output-link-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Junction -Path $probe -Target $destinationPath | Out-Null
try {
    & robocopy.exe $source $destinationPath @copyFlags /Z
    if ($LASTEXITCODE -ge 8) { throw "Robocopy copy failed (exit $LASTEXITCODE). The original output is still in place." }

    & robocopy.exe $source $destinationPath @copyFlags /L
    if ($LASTEXITCODE -ne 0) { throw "Robocopy verification found differences (exit $LASTEXITCODE). The original output is still in place." }

    Rename-Item -LiteralPath $source -NewName (Split-Path -Leaf $backup)
    try {
        Rename-Item -LiteralPath $probe -NewName 'output'
    }
    catch {
        Rename-Item -LiteralPath $backup -NewName 'output'
        throw
    }
}
finally {
    if (Test-Path -LiteralPath $probe -PathType Container) {
        [IO.Directory]::Delete($probe)
    }
}
Write-Output "Output now points to $destinationPath"
Write-Output "Original C: files are retained at $backup"
