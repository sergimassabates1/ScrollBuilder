# Run by ScrollBuilder-Setup.exe (and by the Start menu entry). Puts Ubuntu (WSL2) on Windows if it
# is missing, then runs the guided setup inside it. Running it again continues where it left off.
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'   # without it, `wsl -l` answers in UTF-16 and nothing matches
# What Ubuntu answers is UTF-8. Without this, a Windows user name with accents arrives broken.
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = 'http://127.0.0.1:8790'
# What this script says, to read it back if something fails. What is typed inside Ubuntu (user,
# password, sign in) goes straight to the window and is not written here.
try { Start-Transcript -Path (Join-Path $here 'setup.log') -Force | Out-Null } catch { }

function Pause-Exit($text) {
    Write-Host "`n$text"
    Read-Host 'Press Enter to close this window' | Out-Null
    exit
}
# Never let the window vanish with the error in it.
trap { Pause-Exit "Something went wrong: $_`nNothing is broken: open Scroll Builder again to continue." }

# The name of the installed Ubuntu ("Ubuntu", "Ubuntu-24.04"...), or nothing.
function Get-Ubuntu {
    try { $all = @(wsl.exe -l -q) } catch { return }
    if ($LASTEXITCODE -ne 0) { return }
    $all | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^Ubuntu' } | Sort-Object | Select-Object -First 1
}

$code = ''
try { $code = "$(curl.exe -s -o NUL -w '%{http_code}' --max-time 3 $url)" } catch { }
if ($code -match '^[23]') {
    Write-Host 'Scroll Builder is already running: opening it.'
    Start-Process $url
    exit
}

$distro = Get-Ubuntu
if (-not $distro) {
    Write-Host 'Windows needs Ubuntu (Linux inside Windows). Say Yes when Windows asks for permission.'
    Write-Host 'If Ubuntu asks for a username and a password, make them up and then type: exit'
    Start-Process wsl.exe -ArgumentList '--install', '-d', 'Ubuntu' -Verb RunAs -Wait
    $distro = Get-Ubuntu
}
if (-not $distro) {
    # Continue by itself after the restart.
    Set-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce' 'ScrollBuilderSetup' `
        "powershell.exe -ExecutionPolicy Bypass -File `"$here\setup.ps1`""
    Pause-Exit 'Now restart your computer. The setup continues by itself when you come back.'
}

# A new Ubuntu has no user yet: its own first run asks for one.
$user = (wsl.exe -d $distro --exec whoami)
if ($LASTEXITCODE -ne 0 -or $user -eq 'root') {
    Write-Host 'Ubuntu will ask you to make up a username and a password. Then type: exit'
    wsl.exe -d $distro
}

$inside = (wsl.exe -d $distro --exec wslpath -a ($here -replace '\\', '/'))
$inside = $inside -replace "'", "'\''"   # a Windows user called O'Brien
# tr: files that travelled through Windows may carry CRLF, which sh does not accept.
# --exec, not --: with -- a first shell replaces $f before bash sees it.
Write-Host "Setting up Scroll Builder inside $distro..."
wsl.exe -d $distro --exec bash -lc "mkdir -p ~/.cache/scrollbuilder && for f in setup.sh install.sh; do tr -d '\r' < '$inside/'`$f > ~/.cache/scrollbuilder/`$f; done && sh ~/.cache/scrollbuilder/setup.sh ~/.cache/scrollbuilder"
if ($LASTEXITCODE -ne 0) { Pause-Exit 'The setup did not finish.' }

Start-Process $url
Pause-Exit 'Scroll Builder is ready in your browser.'
