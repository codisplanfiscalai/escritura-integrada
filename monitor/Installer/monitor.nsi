Unicode true
RequestExecutionLevel admin
!include "LogicLib.nsh"
!include "x64.nsh"
!include "nsDialogs.nsh"
Name "Escriture Monitor"
Icon "${MONITOR_ICON}"
UninstallIcon "${MONITOR_ICON}"
BrandingText "Escriture Monitor"
OutFile "${OUTPUT}"
InstallDir "$PROGRAMFILES\Escriture Monitor"
SetCompressor /SOLID lzma
LoadLanguageFile "${NSISDIR}/Contrib/Language files/PortugueseBR.nlf"
Var Mode
Var Named
Var Existing
Var Sh
Page custom AccountPage AccountLeave
Page instfiles

!macro NativePaths
  ${If} ${RunningX64}
    SetRegView 64
    StrCpy $INSTDIR "$PROGRAMFILES64\Escriture Monitor"
    StrCpy $Sh "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  ${Else}
    SetRegView 32
    StrCpy $INSTDIR "$PROGRAMFILES\Escriture Monitor"
    StrCpy $Sh "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  ${EndIf}
!macroend

Function .onInit
  !if "${MONITOR_ARCH}" == "x64"
    ${IfNot} ${RunningX64}
      IfSilent +2
        MessageBox MB_ICONSTOP "Use o instalador de 32 bits neste Windows."
      SetErrorLevel 1633
      Abort
    ${EndIf}
  !endif
  !insertmacro NativePaths
  StrCpy $Mode "dedicated"
  ReadRegStr $Existing HKLM "Software\Escriture\Monitor" "AccountMode"
  System::Call 'kernel32::CreateMutexW(p 0,i 0,w "Global\EscritureMonitor.Instalador")p.r0 ?e'
  Pop $1
  ${If} $1 = 183
    SetErrorLevel 1618
    Abort
  ${EndIf}
FunctionEnd

Function AccountPage
  ${If} $Existing != ""
    Abort
  ${EndIf}
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 0 100% 18u "Conta do serviço de coleta do Escriture Monitor"
  Pop $0
  ${NSD_CreateRadioButton} 0 23u 100% 14u "Conta própria do serviço (NT SERVICE\EscritureMonitor)"
  Pop $0
  ${NSD_Check} $0
  ${NSD_CreateLabel} 8u 40u 94% 26u "Usa o certificado do computador. Conceda à conta do serviço leitura da chave privada e das pastas."
  Pop $0
  ${NSD_CreateRadioButton} 0 72u 100% 14u "Conta Windows da empresa"
  Pop $Named
  ${NSD_CreateLabel} 8u 88u 94% 36u "Usa o A1 pessoal e as permissões de rede dessa conta. O Windows solicitará a credencial durante a instalação."
  Pop $0
  ${NSD_CreateLabel} 0 130u 100% 32u "Em seguida, informe o token emitido em Empresas → Monitor Escriture para vincular a empresa antes de iniciar o serviço."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function AccountLeave
  ${NSD_GetState} $Named $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $Mode "user"
  ${EndIf}
FunctionEnd

Section "Monitor"
  SetShellVarContext all
  !insertmacro NativePaths
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\app.next"
  SetOutPath "$INSTDIR\app.next"
  File /r /x "*.pdb" "${PUBLISH_FILES}"
  SetOutPath "$INSTDIR"
  InitPluginsDir
  File /oname=$PLUGINSDIR\MonitorSetup.ps1 "MonitorSetup.ps1"
  StrCpy $1 ""
  IfSilent 0 +2
    StrCpy $1 "-Silent"
  ExecWait '"$Sh" -NoProfile -ExecutionPolicy Bypass -File "$PLUGINSDIR\MonitorSetup.ps1" -Mode "$Mode" -SourceDirectory "$EXEDIR" $1' $0
  ${If} $0 != 0
    SetErrorLevel 1
    IfSilent +2
      MessageBox MB_ICONSTOP "Instalação interrompida. Confira $INSTDIR\instalacao.log."
    Abort
  ${EndIf}
  File "MonitorSetup.ps1"
  CreateShortcut "$SMPROGRAMS\Escriture Monitor.lnk" "$INSTDIR\app\Escriture.Monitor.exe"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "DisplayIcon" "$INSTDIR\app\Escriture.Monitor.exe,0"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "DisplayName" "Escriture Monitor"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
SectionEnd

Section "Uninstall"
  SetShellVarContext all
  !insertmacro NativePaths
  ExecWait '"$Sh" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\MonitorSetup.ps1" -Action Uninstall' $0
  ${If} $0 != 0
    SetErrorLevel 1
    Abort
  ${EndIf}
  Delete "$SMSTARTUP\Escriture Monitor.lnk"
  Delete "$SMPROGRAMS\Escriture Monitor.lnk"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\app.previous"
  RMDir /r "$INSTDIR\app.next"
  Delete "$INSTDIR\update-*.exe"
  Delete "$INSTDIR\atualizacao.*"
  Delete "$INSTDIR\distribuicao.*"
  Delete "$INSTDIR\instalacao.log"
  Delete "$INSTDIR\MonitorSetup.ps1"
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
SectionEnd
