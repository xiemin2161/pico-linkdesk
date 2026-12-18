Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!define APP "PICO LinkDesk"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\PicoLinkDesk"
Name "${APP} ${VERSION}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\PICO LinkDesk"
InstallDirRegKey HKCU "${KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "PICO 无线调试安装向导"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "PICO LinkDesk"
!define MUI_WELCOMEPAGE_TITLE "欢迎安装 PICO LinkDesk"
!define MUI_WELCOMEPAGE_TEXT "安装后可以通过 Wi-Fi 调试 PICO 头显，让 USB-C 接口留给充电器。$\r$\n$\r$\n如果已打开旧版，请先退出，再单击“下一步”。"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "SimpChinese"
Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "此版本需要 Windows 10 或更高版本的 64 位系统。"
    Abort
  ${EndIf}
FunctionEnd
Section "PICO 无线调试（必选）"
  SectionIn RO
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\PICO 无线调试.lnk" "$INSTDIR\PICO无线调试.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd
Section "创建桌面快捷方式"
  CreateShortcut "$DESKTOP\PICO 无线调试.lnk" "$INSTDIR\PICO无线调试.exe"
SectionEnd
Section "Uninstall"
  Delete "$SMPROGRAMS\PICO 无线调试.lnk"
  Delete "$DESKTOP\PICO 无线调试.lnk"
  !include "${MANIFEST}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${KEY}"
SectionEnd
