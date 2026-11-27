!include LogicLib.nsh
!define ESCRITURA_WINDOWS_PACKAGING "${__FILEDIR__}\..\..\packaging"
Var EscrituraAlreadyInstalled

!macro NSIS_HOOK_PREINSTALL
  StrCpy $EscrituraAlreadyInstalled "0"
  ${If} ${FileExists} "$INSTDIR\escritura-sync.exe"
    StrCpy $EscrituraAlreadyInstalled "1"
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ${Unless} ${Silent}
    ${If} $EscrituraAlreadyInstalled == "0"
      InitPluginsDir
      SetOutPath "$PLUGINSDIR"
      File "${ESCRITURA_WINDOWS_PACKAGING}\setup-windows.ps1"
      File "${ESCRITURA_WINDOWS_PACKAGING}\install-windows.ps1"
      ExecWait 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "$PLUGINSDIR\setup-windows.ps1" -Executable "$INSTDIR\escritura-sync.exe"'
    ${EndIf}
  ${EndUnless}
!macroend
