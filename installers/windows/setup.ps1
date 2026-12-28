# Run by ScrollBuilder-Setup.exe (and by the Start menu entry). Puts Ubuntu (WSL2) on Windows if it
# is missing, then runs the guided setup inside it. Running it again continues where it left off.
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'   # without it, `wsl -l` answers in UTF-16 and nothing matches
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Pause-Exit($text) {
    Write-Host "`n$text"
    Read-Host 'Press Enter to close this window' | Out-Null
    exit
}

$distros = @()
try { $distros = @(wsl.exe -l -q) } catch { }

if (-not ($distros -match '^Ubuntu')) {
    Write-Host 'Windows needs Ubuntu (Linux inside Windows). Say Yes when Windows asks for permission.'
    Start-Process wsl.exe -ArgumentList '--install', '-d', 'Ubuntu' -Verb RunAs -Wait
    # Continue by itself after the restart.
    Set-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce' 'ScrollBuilderSetup' `
        "powershell.exe -ExecutionPolicy Bypass -File `"$here\setup.ps1`""
    Pause-Exit 'Now restart your computer. The setup continues by itself when you come back.'
}

# A new Ubuntu has no user yet: its own first run asks for one.
$user = (wsl.exe -d Ubuntu -- whoami)
if ($LASTEXITCODE -ne 0 -or $user -eq 'root') {
    Write-Host 'Ubuntu will ask you to make up a username and a password. Then type: exit'
    wsl.exe -d Ubuntu
}

$inside = (wsl.exe -d Ubuntu -- wslpath -a ($here -replace '\\', '/'))
# tr: files that travelled through Windows may carry CRLF, which sh does not accept.
wsl.exe -d Ubuntu -- bash -lc "mkdir -p ~/.cache/scrollbuilder && for f in setup.sh install.sh; do tr -d '\r' < '$inside/'`$f > ~/.cache/scrollbuilder/`$f; done && sh ~/.cache/scrollbuilder/setup.sh ~/.cache/scrollbuilder"
if ($LASTEXITCODE -ne 0) { Pause-Exit 'The setup did not finish.' }

Start-Process 'http://127.0.0.1:8790'
Pause-Exit 'Scroll Builder is ready in your browser.'
