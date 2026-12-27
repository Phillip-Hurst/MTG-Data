# Unattended scrape for Windows Task Scheduler.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_scheduled.ps1 `
#       -DataDir  "<workspace>\Standard\scrapes" `
#       -NotesDir "<where the [C] review notes should land>" `
#       -Format   Standard
#
# scrape.bat (from setup_workspace.py) is for a person at a keyboard: it ends
# in `pause`, which holds a scheduled task open until its time limit. This finds
# Python, keeps a log and runs `python mtg.py refresh`, which holds the steps:
# this format first, then every other format in mtg_workspace.json.
#
# Everything is logged to <DataDir>\..\logs\mtg_scrape_<stamp>.log. Exit code 0
# means everything came, 1 that a step failed, 2 that it ran and something is
# missing or needs a look. The same result is in "[C] Data Refresh.md" in
# NotesDir, so nobody has to open a log to find out.
#
# Keep this file strictly ASCII. Windows PowerShell 5.1 reads a BOM-less file
# as ANSI, and one em dash kills the parser before a line runs (2026-06-11).

param(
    [Parameter(Mandatory = $true)][string]$DataDir,
    [Parameter(Mandatory = $true)][string]$NotesDir,
    [string]$Format = 'Standard',
    [string]$Python = '',
    [string]$LogDir = '',
    [int]$LogRetentionDays = 30
)

$ErrorActionPreference = 'Continue'
$env:PYTHONUTF8 = '1'
$env:MTG_RUN_BY = 'schedule'   # Matchup Lab shows this run while it goes, and says who started it
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RepoDir = Split-Path -Parent $PSScriptRoot
$MtgPy   = Join-Path $RepoDir 'mtg.py'
if (-not $LogDir) { $LogDir = Join-Path (Split-Path -Parent $DataDir) 'logs' }

New-Item -ItemType Directory -Path $DataDir  -Force | Out-Null
New-Item -ItemType Directory -Path $NotesDir -Force | Out-Null
New-Item -ItemType Directory -Path $LogDir   -Force | Out-Null

$env:MTG_DATA_DIR   = $DataDir
$env:MTG_OUTPUT_DIR = $NotesDir
$env:MTG_FORMAT     = $Format

$stamp   = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$logFile = Join-Path $LogDir "mtg_scrape_$stamp.log"
$script:Log = [System.IO.StreamWriter]::new($logFile, $true, [System.Text.UTF8Encoding]::new($false))
$script:Log.AutoFlush = $true

function Write-Log($msg) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $msg"
    Write-Host $line
    $script:Log.WriteLine($line)
}

# --- Python: the one that can import playwright wins (guardrail 7) ---
function Find-Python {
    $cands = @()
    if ($Python) { $cands += $Python }
    foreach ($root in @('HKCU:\Software\Python\PythonCore', 'HKLM:\Software\Python\PythonCore')) {
        if (Test-Path $root) {
            Get-ChildItem $root -ErrorAction SilentlyContinue | Sort-Object Name -Descending | ForEach-Object {
                $ep = (Get-ItemProperty -Path "$($_.PSPath)\InstallPath" -ErrorAction SilentlyContinue).ExecutablePath
                if ($ep) { $cands += $ep }
            }
        }
    }
    $c = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($c) { $cands += $c.Path }
    foreach ($p in $cands) {
        if (-not (Test-Path -LiteralPath $p)) { continue }
        & $p -c "import playwright" 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { return $p }
    }
    if ($cands.Count -gt 0) { return $cands[0] }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Log 'ERROR: no python.exe found (registry, PATH, -Python). Nothing ran.'
    $script:Log.Close(); exit 1
}

Write-Log "Scrape run starting. mtg-data at $RepoDir"
Write-Log "Python:  $py"
Write-Log "Data:    $DataDir"
Write-Log "Notes:   $NotesDir"
Write-Log "Format:  $Format"

if (-not (Test-Path -LiteralPath $MtgPy)) {
    Write-Log "ERROR: $MtgPy not found. Is this a 2.0 checkout? Nothing ran."
    $script:Log.Close(); exit 1
}

& $py -c "import playwright" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Log 'playwright missing for this interpreter - installing (one-time)...'
    & $py -m pip install --user --upgrade playwright 2>&1 | ForEach-Object { $script:Log.WriteLine([string]$_) }
}
& $py -m playwright install chromium 2>&1 | ForEach-Object { $script:Log.WriteLine([string]$_) }

function Invoke-Mtg([string[]]$CmdArgs) {
    Write-Log "--- mtg $($CmdArgs -join ' ') ---"
    Push-Location -LiteralPath $RepoDir
    & $py -u $MtgPy @CmdArgs 2>&1 | ForEach-Object {
        $script:Log.WriteLine($(if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }))
    }
    $ec = $LASTEXITCODE
    Pop-Location
    Write-Log "exit code: $ec"
    return $ec
}

$refreshEc = Invoke-Mtg @('refresh')

# --- prune old logs ---
try {
    $cutoff = (Get-Date).AddDays(-$LogRetentionDays)
    Get-ChildItem -LiteralPath $LogDir -Filter 'mtg_scrape_*.log' -File |
        Where-Object { $_.LastWriteTime -lt $cutoff } |
        Remove-Item -Force -ErrorAction SilentlyContinue
} catch { Write-Log "Log prune error: $_" }

if ($refreshEc -eq 0) { Write-Log 'Run finished cleanly.' }
elseif ($refreshEc -eq 2) { Write-Log 'Run finished, and something needs a look: see the summary above.' }
else { Write-Log "Run finished with errors: see the summary above. Exit code $refreshEc." }
$script:Log.Close()
exit $refreshEc
