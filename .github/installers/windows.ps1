# CI only: runs ScrollBuilder-Setup.exe on a Windows runner that already has Ubuntu and checks each step.
$ErrorActionPreference = 'Continue'
$env:WSL_UTF8 = '1'
New-Item -ItemType Directory -Force proof | Out-Null
# As the folder of a Windows user with an accent, a space and an apostrophe in the name.
$dir = "$env:LOCALAPPDATA\José O'Brien\ScrollBuilder"
$lnk = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Scroll Builder.lnk"
function Check($ok, $what) { if (-not $ok) { throw "FAILED: $what" }; "ok: $what" | Tee-Object -Append proof\steps.txt }
function Shot($name) {
    try {
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
        $img = New-Object System.Drawing.Bitmap $b.Width, $b.Height
        [System.Drawing.Graphics]::FromImage($img).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
        $img.Save("$pwd\proof\$name.png")
    } catch { "no screenshot: $_" }
}
function InUbuntu($cmd) { wsl.exe -d Ubuntu -u ci --exec bash -c $cmd }

# For the record: whether a 32-bit PowerShell sees wsl.exe on this machine.
$seen = & "$env:WINDIR\SysWOW64\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "[bool](Get-Command wsl.exe -ErrorAction SilentlyContinue)"
"32-bit PowerShell finds wsl.exe: $seen" | Tee-Object -Append proof\steps.txt

# Not `-Wait`: it would also wait for the window the installer opens.
# `/D=` goes last and without quotes, even with spaces: that is how NSIS reads it.
(Start-Process dist\ScrollBuilder-Setup.exe -ArgumentList "/S /D=$dir" -PassThru).WaitForExit()
Check (Test-Path "$dir\setup.ps1") 'files copied'
Check (Test-Path $lnk) 'Start menu entry'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
"shortcut: $($link.TargetPath)" | Tee-Object -Append proof\steps.txt
Check (Test-Path $link.TargetPath) 'the shortcut points to a PowerShell that exists'

& powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "$dir\setup.ps1" -Demo "$pwd\proof\ventanas"
Check (Test-Path proof\ventanas\es-account.png) 'the window paints every state'

$done = $false
foreach ($i in 1..60) {
    Start-Sleep 10
    InUbuntu 'test -x "$HOME/.local/bin/bandeja"'
    if ($LASTEXITCODE -eq 0) { $done = $true; break }
}
Start-Sleep 15
Shot '1-installer'
Copy-Item "$dir\setup.log" proof\setup-first.log -ErrorAction SilentlyContinue
Check $done 'the .exe alone installed Scroll Builder inside Ubuntu'

# The account is chosen by the person in that window; here it is made by hand.
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object CommandLine -like '*setup.ps1*' |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
wsl.exe --terminate Ubuntu
Start-Sleep 5
InUbuntu "sleep 5; export PATH=`$HOME/.local/bin:`$PATH; printf '%s\n' 'contraseña-de-prueba-1' | bandeja init --no-interactivo --usuario ci --password-stdin --no-abrir"
Check ($LASTEXITCODE -eq 0) 'account created'

# Nobody has an Ubuntu window open now: WSL would switch the app off in seconds if it did not keep
# itself on. Nothing here touches Ubuntu while it waits (that alone would wake it up).
Start-Sleep 120
$code = curl.exe -s -o NUL -w '%{http_code}' --max-time 10 http://127.0.0.1:8790/
Check ($code -match '^[23]') "the app is still on 2 minutes after closing every window (HTTP $code)"

# Second click, from the Start menu: it opens the app.
Start-Process $lnk
Start-Sleep 30
Shot '2-second-click'
$code = curl.exe -s -o NUL -w '%{http_code}' --max-time 10 http://127.0.0.1:8790/
Check ($code -match '^[23]') "the app answers in Windows (HTTP $code)"
Copy-Item "$dir\setup.log" proof\setup-second.log -ErrorAction SilentlyContinue
Check (Select-String -Quiet -Path proof\setup-second.log -Pattern 'already running') 'the second click only opens it'
# Without this, a brand new Edge shows its welcome pages instead of the app.
New-Item -Force HKLM:\SOFTWARE\Policies\Microsoft\Edge | Set-ItemProperty -Name HideFirstRunExperience -Value 1
Start-Process msedge.exe -ArgumentList '--start-maximized', '--no-first-run', 'http://127.0.0.1:8790/'
Start-Sleep 15
Shot '3-browser'

Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object CommandLine -like '*setup.ps1*' |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
(Start-Process "$dir\uninstall.exe" -ArgumentList '/S', "_?=$dir" -PassThru).WaitForExit()
Check (-not (Test-Path $lnk)) 'uninstall removes the Start menu entry'
Get-Process msedge -ErrorAction SilentlyContinue | Stop-Process -Force
# With a limit: this check once hung until the job ran out of time.
$left = Start-Process wsl.exe -ArgumentList '-d', 'Ubuntu', '-u', 'ci', '--exec', 'bash', '-c', '"test -x ~/.local/bin/bandeja"' -NoNewWindow -PassThru
$null = $left.Handle
Check ($left.WaitForExit(180000) -and $left.ExitCode -eq 0) 'uninstall leaves Ubuntu and the data'
wsl.exe --shutdown
exit 0
