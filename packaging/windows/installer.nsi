Unicode True
!ifndef STAGE_DIR
  !define STAGE_DIR "dist/windows/sd2snes-link-ubuntu"
!endif
!ifndef OUTFILE
  !define OUTFILE "dist/packages/sd2snes-link-ubuntu-0.27.0-Windows-Setup.exe"
!endif
!ifndef VERSION
  !define VERSION "0.27.0"
!endif

Name "sd2snes+ Link Bridge"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\sd2snes-link-ubuntu"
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
  CreateShortCut "$SMPROGRAMS\sd2snes+ Link Bridge\sd2snes+ Link Bridge.lnk" "$INSTDIR\sd2snes-link-ubuntu.exe"
  CreateShortCut "$SMPROGRAMS\sd2snes+ Link Bridge\Desinstalar.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortCut "$DESKTOP\sd2snes+ Link Bridge.lnk" "$INSTDIR\sd2snes-link-ubuntu.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "DisplayName" "sd2snes+ Link Bridge"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "Publisher" "sd2snes+ Link Bridge"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "DisplayIcon" "$INSTDIR\sd2snes-link-ubuntu.exe"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\sd2snes+ Link Bridge.lnk"
  RMDir /r "$SMPROGRAMS\sd2snes+ Link Bridge"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\sd2snes-link-ubuntu"
SectionEnd
