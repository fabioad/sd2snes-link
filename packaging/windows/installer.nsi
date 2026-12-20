Unicode True
!ifndef STAGE_DIR
  !define STAGE_DIR "dist/windows/sd2snes-link"
!endif
!ifndef OUTFILE
  !define OUTFILE "dist/packages/sd2snes-link-0.27.0-Windows-Setup.exe"
!endif
!ifndef VERSION
  !define VERSION "0.27.0"
!endif

Name "sd2snes+ Link Bridge"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\sd2snes-link"
RequestExecutionLevel user
SetCompressor /SOLID lzma

Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

Section "Aplicativo (inclui QUsb2Snes)"
  SetOutPath "$INSTDIR"
  File /r "${STAGE_DIR}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\sd2snes+ Link Bridge"
  CreateShortCut "$SMPROGRAMS\sd2snes+ Link Bridge\sd2snes+ Link Bridge.lnk" "$INSTDIR\sd2snes-link.exe"
  CreateShortCut "$SMPROGRAMS\sd2snes+ Link Bridge\Desinstalar.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortCut "$DESKTOP\sd2snes+ Link Bridge.lnk" "$INSTDIR\sd2snes-link.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "DisplayName" "sd2snes+ Link Bridge"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "Publisher" "sd2snes+ Link Bridge"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "DisplayIcon" "$INSTDIR\sd2snes-link.exe"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\sd2snes+ Link Bridge.lnk"
  RMDir /r "$SMPROGRAMS\sd2snes+ Link Bridge"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link"
SectionEnd
