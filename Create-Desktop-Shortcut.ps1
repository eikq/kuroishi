<#
.SYNOPSIS
Creates a Desktop shortcut for Kuroishi using the silent VBScript launcher and bundled icon.
#>
$ErrorActionPreference = "Stop"

$repoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbsPath = Join-Path $repoDir "Kuroishi.vbs"
$iconPath = Join-Path $repoDir "src\kuroishi\assets\kuroishi.ico"

if (-not (Test-Path $vbsPath)) {
    throw "Missing Kuroishi.vbs at $vbsPath"
}

$desktop = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktop "Kuroishi Studio.lnk"

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($lnkPath)
$shortcut.TargetPath = "wscript.exe"
$shortcut.Arguments = "`"$vbsPath`""
$shortcut.WorkingDirectory = $repoDir
$shortcut.Description = "Kuroishi Studio — Local Blackwell Companion for Basalt"
if (Test-Path $iconPath) {
    $shortcut.IconLocation = "$iconPath,0"
}
$shortcut.Save()

Write-Host "Created desktop shortcut: $lnkPath"
