Unicode true
Name "OLL Digitizing Suite"
OutFile "../release-output/OLL-Setup.exe"
InstallDir "$LOCALAPPDATA\OLL Digitizing Suite"
RequestExecutionLevel user
Icon "../logo.ico"
UninstallIcon "../logo.ico"
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
Section
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "../setup-stage/windows/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\OLL Digitizing Suite"
  CreateShortCut "$SMPROGRAMS\OLL Digitizing Suite\Uninstall OLL.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortCut "$SMPROGRAMS\OLL Digitizing Suite\OLL Digitizing Suite.lnk" "$INSTDIR\Start.bat" "" "$INSTDIR\logo.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite" "DisplayName" "OLL Digitizing Suite"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite" "DisplayIcon" "$INSTDIR\logo.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite" "Publisher" "Our Legacy Lives"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite" "NoRepair" 1
  ExecWait '"$SYSDIR\cmd.exe" /D /C ""$INSTDIR\Install tools.bat""' $0
  IntCmp $0 0 done
  MessageBox MB_ICONSTOP "Setup did not complete. Please close this installer and retry."
  SetErrorLevel 1
  Abort
  done:
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "Close OLL Digitizing Suite and finish all recordings before continuing. Recordings and unknown files will be retained." IDOK +2
  Abort
  IfFileExists "$INSTDIR\.updates\lock" 0 unlocked
  ClearErrors
  FileOpen $0 "$INSTDIR\.updates\lock" a
  IfErrors busy
  FileClose $0
  unlocked:
  ; Only remove explicitly known application files. Keep unknown files and directories.
  Delete "$INSTDIR\launcher.py"
  Delete "$INSTDIR\suite.py"
  Delete "$INSTDIR\tape_digitizer.py"
  Delete "$INSTDIR\disc_ripper.py"
  Delete "$INSTDIR\native_cd.py"
  Delete "$INSTDIR\embedded.py"
  Delete "$INSTDIR\updater.py"
  Delete "$INSTDIR\version.txt"
  Delete "$INSTDIR\update-config.json"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\create_shortcut.py"
  Delete "$INSTDIR\install_handbrake.py"
  Delete "$INSTDIR\logo.png"
  Delete "$INSTDIR\logo.ico"
  Delete "$INSTDIR\logo.icns"
  Delete "$INSTDIR\Start.bat"
  Delete "$INSTDIR\Start.command"
  Delete "$INSTDIR\Install tools.bat"
  Delete "$INSTDIR\Install tools.command"
  ; Leave internal folders as a safety measure: recordings may be stored anywhere.
  Delete "$DESKTOP\OLL Digitizing Suite.lnk"
  Delete "$SMPROGRAMS\OLL Digitizing Suite\Uninstall OLL.lnk"
  Delete "$SMPROGRAMS\OLL Digitizing Suite\OLL Digitizing Suite.lnk"
  RMDir "$SMPROGRAMS\OLL Digitizing Suite"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\OLL Digitizing Suite"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  MessageBox MB_OK "OLL has been unregistered. Any remaining files, settings and internal folders are retained in $INSTDIR. Shared tools were not removed."
  Goto finished
  busy:
  MessageBox MB_ICONSTOP "Close OLL Digitizing Suite before uninstalling."
  Abort
  finished:
SectionEnd
