; ScrollBuilder-Setup.exe. Per user (no administrator): copies the setup scripts, adds a Start menu
; entry and opens the setup window (no console). Only Windows itself asks for permission, to install Ubuntu.
; Build from the repository root, after making dist/scrollbuilder.ico from the logo (see installers.yml):
;   makensis -DROOT=. -DOUT=dist installers/windows/scrollbuilder.nsi
Unicode true
!include "LogicLib.nsh"
!include "x64.nsh"
Name "Scroll Builder"
OutFile "${OUT}/ScrollBuilder-Setup.exe"
Icon "${OUT}/scrollbuilder.ico"
UninstallIcon "${OUT}/scrollbuilder.ico"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\ScrollBuilder"
ShowInstDetails nevershow
AutoCloseWindow true
Page instfiles
UninstPage instfiles

Section
  SetOutPath "$INSTDIR"
  File "${ROOT}/install.sh"
  File "${ROOT}/installers/setup.sh"
  File "${ROOT}/installers/windows/setup.ps1"
  File "${ROOT}/installers/ui/textos.json"
  File "${ROOT}/src/bandeja/telemetria_responsable.json"
  File "/oname=icon.png" "${ROOT}/src/bandeja/web/icon-192.png"
  File "${OUT}/scrollbuilder.ico"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  ; Explorer is 64-bit: it reads this System32 path as the real one. conhost --headless: no console at
  ; all (-WindowStyle Hidden still leaves one where Windows Terminal is the default).
  CreateShortcut "$SMPROGRAMS\Scroll Builder.lnk" "$SYSDIR\conhost.exe" '--headless "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\setup.ps1"' "$INSTDIR\scrollbuilder.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder" "DisplayName" "Scroll Builder (setup)"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder" "DisplayIcon" "$INSTDIR\scrollbuilder.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder" "UninstallString" '"$INSTDIR\uninstall.exe"'
  ; This installer is 32-bit: its own System32 is swapped for another folder, without the wsl.exe
  ; that comes with Windows. sysnative is the real one.
  StrCpy $0 "$SYSDIR"
  ${If} ${RunningX64}
    StrCpy $0 "$WINDIR\sysnative"
  ${EndIf}
  Exec '"$0\conhost.exe" --headless "$0\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\setup.ps1"'
SectionEnd

; Removes only what this installer put on Windows. Ubuntu and your data inside it stay.
Section "Uninstall"
  Delete "$SMPROGRAMS\Scroll Builder.lnk"
  Delete "$INSTDIR\install.sh"
  Delete "$INSTDIR\setup.sh"
  Delete "$INSTDIR\setup.ps1"
  Delete "$INSTDIR\setup.log"
  Delete "$INSTDIR\url.txt"
  Delete "$INSTDIR\textos.json"
  Delete "$INSTDIR\telemetria_responsable.json"
  Delete "$INSTDIR\icon.png"
  Delete "$INSTDIR\scrollbuilder.ico"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\RunOnce" "ScrollBuilderSetup"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder"
SectionEnd
