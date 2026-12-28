; ScrollBuilder-Setup.exe. Per user (no administrator): copies the setup scripts, adds a Start menu
; entry and runs the guided setup. Only Windows itself asks for permission, to install Ubuntu.
; Build from the repository root: makensis -DROOT=. -DOUT=dist installers/windows/scrollbuilder.nsi
Unicode true
Name "Scroll Builder"
OutFile "${OUT}/ScrollBuilder-Setup.exe"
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
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Scroll Builder.lnk" "powershell.exe" '-ExecutionPolicy Bypass -File "$INSTDIR\setup.ps1"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder" "DisplayName" "Scroll Builder (setup)"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder" "UninstallString" '"$INSTDIR\uninstall.exe"'
  Exec 'powershell.exe -ExecutionPolicy Bypass -File "$INSTDIR\setup.ps1"'
SectionEnd

; Removes only what this installer put on Windows. Ubuntu and your data inside it stay.
Section "Uninstall"
  Delete "$SMPROGRAMS\Scroll Builder.lnk"
  Delete "$INSTDIR\install.sh"
  Delete "$INSTDIR\setup.sh"
  Delete "$INSTDIR\setup.ps1"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScrollBuilder"
SectionEnd
