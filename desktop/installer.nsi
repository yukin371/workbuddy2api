; WorkBuddy2API Windows x64 installer (NSIS)
; Built by scripts/build_desktop.py; version and payload are passed with /D.
Unicode True
!ifndef VERSION
  !error "VERSION define is required (/DVERSION=1.2.3)"
!endif
!ifndef PAYLOAD_DIR
  !error "PAYLOAD_DIR define is required (folder containing the built onedir files)"
!endif
!ifndef PAYLOAD_EXE
  !error "PAYLOAD_EXE define is required (main EXE file name)"
!endif
!ifndef OUT_FILE
  !error "OUT_FILE define is required"
!endif
!ifndef ENTRY_EXE
  !define ENTRY_EXE "WorkBuddy2API.exe"
!endif
!define KILL_OLD_PS "JABkAGkAcgAgAD0AIAAkAGUAbgB2ADoAVwBCAF8ASQBOAFMAVABBAEwATABfAEQASQBSAAoAaQBmACAAKAAkAGQAaQByACkAIAB7AAoAIAAgACQAZgB1AGwAbAAgAD0AIABbAEkATwAuAFAAYQB0AGgAXQA6ADoARwBlAHQARgB1AGwAbABQAGEAdABoACgAJABkAGkAcgApAC4AVAByAGkAbQBFAG4AZAAoACcAXABcACcAKQAuAFQAbwBMAG8AdwBlAHIASQBuAHYAYQByAGkAYQBuAHQAKAApACAAKwAgACcAXABcACcACgAgACAARwBlAHQALQBDAGkAbQBJAG4AcwB0AGEAbgBjAGUAIABXAGkAbgAzADIAXwBQAHIAbwBjAGUAcwBzACAALQBFAHIAcgBvAHIAQQBjAHQAaQBvAG4AIABTAGkAbABlAG4AdABsAHkAQwBvAG4AdABpAG4AdQBlACAAfAAKACAAIAAgACAAVwBoAGUAcgBlAC0ATwBiAGoAZQBjAHQAIAB7ACAAJABfAC4ARQB4AGUAYwB1AHQAYQBiAGwAZQBQAGEAdABoACAALQBhAG4AZAAgACQAXwAuAEUAeABlAGMAdQB0AGEAYgBsAGUAUABhAHQAaAAuAFQAbwBMAG8AdwBlAHIASQBuAHYAYQByAGkAYQBuAHQAKAApAC4AUwB0AGEAcgB0AHMAVwBpAHQAaAAoACQAZgB1AGwAbAApACAAfQAgAHwACgAgACAAIAAgAEYAbwByAEUAYQBjAGgALQBPAGIAagBlAGMAdAAgAHsAIABTAHQAbwBwAC0AUAByAG8AYwBlAHMAcwAgAC0ASQBkACAAJABfAC4AUAByAG8AYwBlAHMAcwBJAGQAIAAtAEYAbwByAGMAZQAgAC0ARQByAHIAbwByAEEAYwB0AGkAbwBuACAAUwBpAGwAZQBuAHQAbAB5AEMAbwBuAHQAaQBuAHUAZQAgAH0ACgB9AAoA"

Name "WorkBuddy2API"
Caption "WorkBuddy2API 安装程序"
UninstallCaption "卸载 WorkBuddy2API"
BrandingText "WorkBuddy2API"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\WorkBuddy2API"
InstallDirRegKey HKCU "Software\WorkBuddy2API" "InstallDir"
RequestExecutionLevel user
ShowInstDetails show
ShowUninstDetails show

!include "MUI2.nsh"
!define MUI_ABORTWARNING
!ifdef ICON_FILE
  !define MUI_ICON "${ICON_FILE}"
  !define MUI_UNICON "${ICON_FILE}"
!endif
!define MUI_FINISHPAGE_RUN "$INSTDIR\${ENTRY_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "立即运行 WorkBuddy2API"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_LINK "打开项目主页"
!define MUI_FINISHPAGE_LINK_LOCATION "https://github.com/yukin371/workbuddy2api"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"

; VIProductVersion 只接受 X.X.X.X 数字，beta 等后缀由 VERSION_NUMERIC 拆出。
!ifndef VERSION_NUMERIC
  !define VERSION_NUMERIC "${VERSION}"
!endif
VIProductVersion "${VERSION_NUMERIC}"
VIAddVersionKey "ProductName" "WorkBuddy2API"
VIAddVersionKey "CompanyName" "WorkBuddy2API"
VIAddVersionKey "FileDescription" "WorkBuddy2API Installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "WorkBuddy2API"

!macro StopRunning
  System::Call 'kernel32::SetEnvironmentVariable(t "WB_INSTALL_DIR", t "$INSTDIR")'
  nsExec::Exec '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -EncodedCommand ${KILL_OLD_PS}'
  Sleep 800
!macroend

Section "WorkBuddy2API" SecMain
  SectionIn RO
  !insertmacro StopRunning
  SetOutPath "$INSTDIR"
  CreateDirectory "$INSTDIR\_releases"
  SetOutPath "$INSTDIR\_releases"
  File "${PAYLOAD_DIR}\${PAYLOAD_EXE}"
  SetOutPath "$INSTDIR"
  File "${PAYLOAD_DIR}\${ENTRY_EXE}"
  File /r "${PAYLOAD_DIR}\_internal"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\WorkBuddy2API"
  CreateShortcut "$SMPROGRAMS\WorkBuddy2API\WorkBuddy2API.lnk" "$INSTDIR\${ENTRY_EXE}" "" "$INSTDIR\${ENTRY_EXE}" 0
  CreateShortcut "$SMPROGRAMS\WorkBuddy2API\卸载 WorkBuddy2API.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\WorkBuddy2API" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\WorkBuddy2API" "Version" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "DisplayName" "WorkBuddy2API"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "Publisher" "WorkBuddy2API"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "DisplayIcon" "$INSTDIR\${ENTRY_EXE}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API" "NoRepair" 1
SectionEnd

Section "Desktop shortcut" SecDesktop
  CreateShortcut "$DESKTOP\WorkBuddy2API.lnk" "$INSTDIR\${ENTRY_EXE}" "" "$INSTDIR\${ENTRY_EXE}" 0
SectionEnd

LangString DESC_SecMain ${LANG_SIMPCHINESE} "WorkBuddy2API 主程序与运行文件。"
LangString DESC_SecMain ${LANG_ENGLISH} "WorkBuddy2API application files."
LangString DESC_SecDesktop ${LANG_SIMPCHINESE} "在桌面创建快捷方式。"
LangString DESC_SecDesktop ${LANG_ENGLISH} "Create a desktop shortcut."

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} $(DESC_SecMain)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_SecDesktop)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  !insertmacro StopRunning
  Delete "$SMPROGRAMS\WorkBuddy2API\WorkBuddy2API.lnk"
  Delete "$SMPROGRAMS\WorkBuddy2API\卸载 WorkBuddy2API.lnk"
  RMDir "$SMPROGRAMS\WorkBuddy2API"
  Delete "$DESKTOP\WorkBuddy2API.lnk"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\_update"
  Delete "$INSTDIR\WorkBuddy2API.exe"
  RMDir /r "$INSTDIR\_releases"
  RMDir /r "$INSTDIR\_internal.previous"
  Delete "$INSTDIR\WorkBuddy2API-*-windows-x64.exe"
  Delete "$INSTDIR\WorkBuddy2API-*-windows-x64.exe.sha256"
  Delete "$INSTDIR\desktop.lock"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy2API"
  DeleteRegKey HKCU "Software\WorkBuddy2API"
SectionEnd
