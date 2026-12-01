<#
Start Docker Desktop safely on this Windows PC (NEXUS AI).

Why: after sleep / Windows "Fast Startup" shutdowns, Docker Desktop can leave Unix-socket files behind in
%LOCALAPPDATA%\Docker\run and %LOCALAPPDATA%\docker-secrets-engine that Windows then refuses to open or delete
("The file cannot be accessed by the system", error 1920) until a real restart. Docker Desktop tries to delete them
at start-up, fails, and shows "An unexpected error occurred". Moving the folder aside always works; Docker recreates it.

What this script does:
  1. If Docker Desktop is already running and its engine answers, it does nothing.
  2. Otherwise it closes any half-started Docker processes, checks the two socket folders and, if any file in them
     cannot be deleted, renames the folder to <name>.stale-<timestamp>.
  3. Tries to delete old *.stale-* folders (works after a real restart; skipped silently otherwise).
  4. Starts Docker Desktop and waits (up to 4 minutes) for the engine.

Usage (PowerShell):  powershell -ExecutionPolicy Bypass -File scripts\start_docker.ps1
#>
[CmdletBinding()]
param([int]$WaitSeconds = 240)

$ErrorActionPreference = 'Stop'
$local = $env:LOCALAPPDATA
if ([string]::IsNullOrWhiteSpace($local)) { throw 'LOCALAPPDATA is not set' }
$exe = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
if (-not (Test-Path $exe)) { throw "Docker Desktop not found at $exe" }

function Test-Engine {
    # `docker info` can hang while Docker Desktop is half-started, so give it 10 seconds at most.
    $p = Start-Process -FilePath 'docker' -ArgumentList @('info', '--format', '{{.ServerVersion}}') `
        -NoNewWindow -PassThru -RedirectStandardOutput ([System.IO.Path]::GetTempFileName()) `
        -RedirectStandardError ([System.IO.Path]::GetTempFileName())
    if (-not $p.WaitForExit(10000)) {
        try { $p.Kill() } catch { }
        return $false
    }
    return $p.ExitCode -eq 0
}

if ((Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue) -and (Test-Engine)) {
    Write-Host 'Docker Desktop is already running.'
    exit 0
}

Write-Host 'Closing any half-started Docker processes...'
Get-Process | Where-Object { $_.ProcessName -match '^(Docker Desktop|com\.docker\..+)$' } |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
foreach ($dir in @((Join-Path $local 'Docker\run'), (Join-Path $local 'docker-secrets-engine'))) {
    if (-not (Test-Path -LiteralPath $dir)) { continue }
    # A stale socket may not even be listable as a file, so list raw names (.NET) and treat anything that is
    # still there after a delete attempt as stuck.
    foreach ($p in [System.IO.Directory]::EnumerateFileSystemEntries($dir)) {
        try { Remove-Item -LiteralPath $p -Force -ErrorAction Stop } catch { }
    }
    $stuck = @([System.IO.Directory]::EnumerateFileSystemEntries($dir) | ForEach-Object { Split-Path $_ -Leaf })
    if ($stuck.Count -gt 0) {
        $new = "$(Split-Path $dir -Leaf).stale-$stamp"
        Rename-Item -LiteralPath $dir -NewName $new
        Write-Host "Moved $dir aside ($($stuck -join ', ') could not be deleted) -> $new"
    }
}

foreach ($parent in @((Join-Path $local 'Docker'), $local)) {
    Get-ChildItem -LiteralPath $parent -Directory -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^(run|docker-secrets-engine)\.stale' } |
        ForEach-Object {
            try { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction Stop; Write-Host "Removed old $($_.Name)" }
            catch { }  # still locked until a real restart; harmless (a few empty entries)
        }
}

Write-Host 'Starting Docker Desktop...'
Start-Process -FilePath $exe
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 5
    if (Test-Engine) { Write-Host 'Docker engine is up.'; exit 0 }
}
Write-Warning "Docker engine did not answer within $WaitSeconds s. See $local\Docker\backend.error.json"
exit 1
