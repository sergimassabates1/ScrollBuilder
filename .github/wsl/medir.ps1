# Abre una "ventana" de Ubuntu, la cierra y mira a los 5 minutos si la app responde desde Windows.
param([string]$Distro, [int]$Segundos = 330)
$ErrorActionPreference = 'Continue'
$env:WSL_UTF8 = '1'
$url = 'http://127.0.0.1:8790/'
function Codigo { curl.exe -s -o NUL -w '%{http_code}' --max-time 10 $url }
function Vivas { (wsl.exe --list --running --quiet | Out-String).Trim() -replace '\s+', ',' }

$ventana = Start-Process wsl.exe -ArgumentList '-d', $Distro -PassThru
Start-Sleep 30
$antes = Codigo
"con la ventana abierta: HTTP $antes"
if ($antes -notmatch '^[23]') { throw "la app no responde ni con la ventana abierta" }

Stop-Process -Id $ventana.Id -Force -ErrorAction SilentlyContinue
"ventana cerrada"

# Mientras espera no se toca la distro ni la app: `--list` no la despierta.
for ($t = 15; $t -le $Segundos; $t += 15) {
  Start-Sleep 15
  "t=${t}s distros vivas: [$(Vivas)]"
}
$despues = Codigo
"RESULTADO abierta=$antes tras_${Segundos}s=$despues vivas=[$(Vivas)]"
"Ventana abierta: HTTP $antes. $Segundos s despues de cerrarla: HTTP $despues." >> $env:GITHUB_STEP_SUMMARY
if ($despues -notmatch '^[23]') { throw "la app no responde tras cerrar la ventana" }
