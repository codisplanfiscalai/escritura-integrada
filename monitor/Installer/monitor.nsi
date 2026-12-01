Unicode true
RequestExecutionLevel user
Name "Escriture Monitor"
Icon "${MONITOR_ICON}"
UninstallIcon "${MONITOR_ICON}"
BrandingText "Escriture Monitor"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\Escriture Monitor"
SetCompressor /SOLID lzma
LoadLanguageFile "${NSISDIR}/Contrib/Language files/PortugueseBR.nlf"
Page instfiles
Section "Monitor"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r /x "*.pdb" "${PUBLISH_FILES}"
  Rename "$SMPROGRAMS\Monitor Escriture.lnk" "$SMPROGRAMS\Escriture Monitor.lnk"
  Rename "$SMSTARTUP\Monitor Escriture.lnk" "$SMSTARTUP\Escriture Monitor.lnk"
  CreateShortcut "$SMPROGRAMS\Escriture Monitor.lnk" "$INSTDIR\Escriture.Monitor.exe"
  CreateShortcut "$SMSTARTUP\Escriture Monitor.lnk" "$INSTDIR\Escriture.Monitor.exe" "--minimizado"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "DisplayIcon" "$INSTDIR\Escriture.Monitor.exe,0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "DisplayName" "Escriture Monitor"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  Delete "$SMSTARTUP\Escriture Monitor.lnk"
  Delete "$SMPROGRAMS\Escriture Monitor.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor"
  !include "${FILELIST}"
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
SectionEnd
