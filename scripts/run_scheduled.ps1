# Unattended scrape for Windows Task Scheduler.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_scheduled.ps1 `
#       -DataDir  "<workspace>\Standard\scrapes" `
#       -NotesDir "<where the [C] review notes should land>" `
#       -Format   Standard
#
# scrape.bat (from setup_workspace.py) is for a person at a keyboard: it ends
# in `pause`, which holds a scheduled task open until its time limit, and it
# only runs the two fetchers. This runs the whole chain the old vault wrapper
# (Run-MtgScrapes.ps1) ran, against the 2.0 layout:
#
#   fetch-mtgtop8-events -> fetch-mtgo -> classify-decks -> fetch-melee (validate, corrections, audit)
#   -> build-baseline -> update-archetypes -> build-refs-from-melee
#
# Every step is logged to <DataDir>\..\logs\mtg_scrape_<stamp>.log. Exit code
# 0 means every step ran clean, 1 means a fetcher failed. A step after a failed
# fetcher is skipped and the log says so.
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

# --- mtgtop8 (plain HTTP, labelled lists; its own failure stops nothing) ---
[void](Invoke-Mtg @('fetch-mtgtop8-events', '--format', $Format))

# --- MTGO ---
$mtgoEc = Invoke-Mtg @('fetch-mtgo', '--format', $Format)
if ($mtgoEc -eq 0) {
    [void](Invoke-Mtg @('classify-decks'))
} else {
    Write-Log 'Skipping classify-decks: fetch-mtgo did not finish cleanly.'
}

# --- melee (fetch-melee validates, reapplies corrections and audits refs) ---
$meleeEc = Invoke-Mtg @('fetch-melee', '--format', $Format)
if ($meleeEc -eq 0) {
    $label = "Auto $(Get-Date -Format 'yyyy-MM-dd')"
    [void](Invoke-Mtg @('build-baseline', '--label', $label, '--md-dir', (Join-Path $NotesDir 'Snapshots')))
    [void](Invoke-Mtg @('update-archetypes'))
    [void](Invoke-Mtg @('build-refs-from-melee', '--max-per-arch', '10'))
} else {
    Write-Log "Skipping baseline/archetypes/refs: fetch-melee exit code was $meleeEc."
}

# --- prune old logs ---
try {
    $cutoff = (Get-Date).AddDays(-$LogRetentionDays)
    Get-ChildItem -LiteralPath $LogDir -Filter 'mtg_scrape_*.log' -File |
        Where-Object { $_.LastWriteTime -lt $cutoff } |
        Remove-Item -Force -ErrorAction SilentlyContinue
} catch { Write-Log "Log prune error: $_" }

if ($mtgoEc -ne 0 -or $meleeEc -ne 0) {
    Write-Log "Run finished with errors. MTGO=$mtgoEc Melee=$meleeEc"
    $script:Log.Close(); exit 1
}

# A fetcher that exits 0 having fetched nothing looks exactly like one that
# worked (2026-10-26: mtgo.com and Goldfish both timed out, every step exited
# 0, the log said "finished cleanly"). Say so, and exit 2 so Task Scheduler's
# Last Run Result shows it.
$quiet = @()
$logText = Get-Content -LiteralPath $logFile -Raw -Encoding UTF8
if ($logText -match 'Done\. 0 new deck entries logged') { $quiet += 'MTGO returned no new decks' }
if ($logText -match '[1-9]\d* to fetch' -and $logText -match 'Done\. 0 event\(s\), 0 deck\(s\)') { $quiet += 'MTGO listed events but none could be read' }
if ($logText -match 'Tournaments found: 0') { $quiet += 'melee discovery found no events' }
if ($logText -match 'Discovery is incomplete') { $quiet += 'melee discovery stopped early' }
if ($quiet.Count -gt 0) {
    Write-Log "Run finished, but: $($quiet -join '; '). Check the sources before trusting this run."
    $script:Log.Close(); exit 2
}
Write-Log 'Run finished cleanly.'
$script:Log.Close()
exit 0
