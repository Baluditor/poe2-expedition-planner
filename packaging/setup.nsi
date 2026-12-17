Unicode True
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!define APP "Expedition Planner"
!define EXE "${APP}.exe"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Baluditor.ExpeditionPlanner"
!define MUI_ICON "${WORK}\planner.ico"
!define MUI_UNICON "${WORK}\planner.ico"

Name "${APP}"
OutFile "${OUTPUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${APP}"
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 32
ShowInstDetails nevershow
ShowUninstDetails nevershow
AutoCloseWindow true
BrandingText "Expedition Planner   /   ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "${APP} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Expedition Planner contributors"

!define MUI_INSTFILESPAGE_HEADER_TEXT "Installing Expedition Planner"
!define MUI_INSTFILESPAGE_HEADER_SUBTEXT "The planner will open when setup finishes."
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Expedition Planner is ready"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "Open it again from the desktop or Start menu."
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "Expedition Planner needs 64-bit Windows 10 or later." /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
FunctionEnd

!macro CheckClosed
  retry:
    IfFileExists "$INSTDIR\${EXE}" 0 done
    ClearErrors
    FileOpen $0 "$INSTDIR\${EXE}" a
    IfErrors busy
    FileClose $0
    Goto done
  busy:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Close Expedition Planner and click Retry." /SD IDCANCEL IDRETRY retry
    SetErrorLevel 2
    Abort
  done:
!macroend

Section "Install"
  SetShellVarContext current
  !insertmacro CheckClosed
  SetOutPath "$INSTDIR"
  SetOverwrite on
  DetailPrint "Installing the planner and English text recognition"
  File /r "${BUNDLE}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  SetOutPath "$DOCUMENTS"
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}"
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${EXE}"
SectionEnd

Function .onInstSuccess
  IfSilent finished
  SetOutPath "$DOCUMENTS"
  Exec '"$INSTDIR\${EXE}"'
  IfErrors 0 finished
  MessageBox MB_OK|MB_ICONINFORMATION "Setup finished. Open Expedition Planner from the Start menu."
  finished:
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro CheckClosed
  Delete "$DESKTOP\${APP}.lnk"
  Delete "$SMPROGRAMS\${APP}.lnk"
  DeleteRegKey HKCU "${KEY}"
  !include "${WORK}\remove.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
