<#
.SYNOPSIS
1-click Windows installer for Kuroishi (pure Python 3.10–3.14 stdlib, 0 MiB UI VRAM).
.EXAMPLE
irm https://raw.githubusercontent.com/eikq/kuroishi/main/install.ps1 | iex
#>
param(
    [string]$RepoUrl = "https://github.com/eikq/kuroishi.git",
    [string]$InstallDir = "$env:LOCALAPPDATA\Kuroishi\app",
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"

Write-Host "Installing Kuroishi Studio..." -ForegroundColor Cyan

# Locate Python 3.10+
$pythonCmd = $null
$verCheck = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -c $verCheck 2>$null
    if ($LASTEXITCODE -eq 0) {
        $pythonCmd = @("py", "-3")
    }
}
if (-not $pythonCmd -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python -c $verCheck 2>$null
    if ($LASTEXITCODE -eq 0) {
        $pythonCmd = @("python")
    }
}
if (-not $pythonCmd) {
    Write-Host "Python 3.10+ not found. Install Python 3.12 via:" -ForegroundColor Yellow
    Write-Host "  winget install Python.Python.3.12" -ForegroundColor White
    exit 1
}

# Prefer uv/pipx if available, else clean local checkout/venv in %LOCALAPPDATA%\Kuroishi\app
if (Get-Command uv -ErrorAction SilentlyContinue) {
    Write-Host "Installing via uv tool..." -ForegroundColor Cyan
    & uv tool install --force "git+$RepoUrl"
    if ($LASTEXITCODE -eq 0) {
        & kuroishi --install-desktop
        Write-Host "Kuroishi Studio installed! Launching the 5-step Guided Setup Wizard..." -ForegroundColor Green
        Write-Host "  (Auto-detects your GPU & RAM, asks what kind of work you want to do, and tunes context size safely.)" -ForegroundColor Gray
        if (-not $NoLaunch) { Start-Process kuroishi }
        exit 0
    }
}

if (Get-Command pipx -ErrorAction SilentlyContinue) {
    Write-Host "Installing via pipx..." -ForegroundColor Cyan
    & pipx install --force "git+$RepoUrl"
    if ($LASTEXITCODE -eq 0) {
        & kuroishi --install-desktop
        Write-Host "Kuroishi Studio installed! Launching the 5-step Guided Setup Wizard..." -ForegroundColor Green
        Write-Host "  (Auto-detects your GPU & RAM, asks what kind of work you want to do, and tunes context size safely.)" -ForegroundColor Gray
        if (-not $NoLaunch) { Start-Process kuroishi }
        exit 0
    }
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$venvDir = Join-Path $InstallDir ".venv"
if (-not (Test-Path (Join-Path $venvDir "Scripts\python.exe"))) {
    Write-Host "Creating isolated environment in $venvDir..." -ForegroundColor Cyan
    if ($pythonCmd.Length -eq 2) {
        & $pythonCmd[0] $pythonCmd[1] -m venv $venvDir
    } else {
        & $pythonCmd[0] -m venv $venvDir
    }
}

$venvPip = Join-Path $venvDir "Scripts\pip.exe"
$venvPy = Join-Path $venvDir "Scripts\python.exe"
$venvPyw = Join-Path $venvDir "Scripts\pythonw.exe"

Write-Host "Installing Kuroishi package..." -ForegroundColor Cyan
& $venvPip install --upgrade "git+$RepoUrl"
if ($LASTEXITCODE -ne 0) {
    throw "pip install failed (exit code $LASTEXITCODE)"
}

& $venvPy -m kuroishi --install-desktop
Write-Host "Kuroishi Studio installed cleanly! Launching the 5-step Guided Setup Wizard..." -ForegroundColor Green
Write-Host "  (Auto-detects your GPU & RAM, asks what kind of work you want to do, and tunes context size safely.)" -ForegroundColor Gray
if (-not $NoLaunch) {
    $runner = if (Test-Path $venvPyw) { $venvPyw } else { $venvPy }
    Start-Process -FilePath $runner -ArgumentList "-m", "kuroishi"
}
