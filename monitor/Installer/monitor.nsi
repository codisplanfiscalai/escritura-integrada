Unicode true
RequestExecutionLevel user
Name "Monitor de documentos Escriture"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\Escriture Monitor"
SetCompressor /SOLID lzma
LoadLanguageFile "${NSISDIR}/Contrib/Language files/PortugueseBR.nlf"
Page instfiles
Section "Monitor"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r /x "*.pdb" "${PUBLISH_FILES}"
  CreateShortcut "$SMPROGRAMS\Monitor Escriture.lnk" "$INSTDIR\Escriture.Monitor.exe"
  CreateShortcut "$SMSTARTUP\Monitor Escriture.lnk" "$INSTDIR\Escriture.Monitor.exe" "--minimizado"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "DisplayName" "Monitor de documentos Escriture"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  Delete "$SMSTARTUP\Monitor Escriture.lnk"
  Delete "$SMPROGRAMS\Monitor Escriture.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\EscritureMonitor"
  !include "${FILELIST}"
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
SectionEnd
