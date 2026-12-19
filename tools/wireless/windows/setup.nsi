Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!define APP "VR LinkDesk"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\PicoLinkDesk"
Name "${APP} ${VERSION}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\VR LinkDesk"
InstallDirRegKey HKCU "${KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
AllowSkipFiles off
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "VR LinkDesk安装向导"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "VR LinkDesk"
!define MUI_WELCOMEPAGE_TITLE "欢迎安装 VR LinkDesk"
!define MUI_WELCOMEPAGE_TEXT "通过 USB 或 Wi-Fi 管理 PICO 和 Quest 头显，拖入 APK 或 ZIP 进行安装。$\r$\n$\r$\n通过应用内更新时，安装成功后会自动打开新版。手动安装前请先退出旧版。"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipUpdateFinish
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "SimpChinese"
Function .onVerifyInstDir
  ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
  ${If} $0 != ""
  ${AndIf} $0 != $INSTDIR
    IfFileExists "$0\Uninstall.exe" 0 +2
    Abort
  ${EndIf}
FunctionEnd
Var OnlineUpdate
Function SkipUpdateFinish
  ${If} $OnlineUpdate == 1
    Abort
  ${EndIf}
FunctionEnd

Function .onInstSuccess
  ${If} $OnlineUpdate == 1
    SetOutPath "$INSTDIR"
    ClearErrors
    Exec '"$INSTDIR\VR LinkDesk.exe"'
    ${If} ${Errors}
      MessageBox MB_OK|MB_ICONEXCLAMATION "新版已安装，但无法自动启动。请从开始菜单打开 VR LinkDesk。"
    ${EndIf}
  ${EndIf}
FunctionEnd

Function .onInit
  ${GetParameters} $0
  ${If} $0 == "/LINKDESKUPDATE"
    StrCpy $OnlineUpdate 1
  ${EndIf}
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "此版本需要 Windows 10 或更高版本的 64 位系统。"
    Abort
  ${EndIf}
FunctionEnd

Var KeepAdb
Var KeepAdbApi
Var KeepAdbUsbApi

!macro CheckWritable FILE
  Push "${FILE}"
  Call RequireWritable
!macroend

Function RequireWritable
  Pop $0
  ; GENERIC_WRITE, exclusive access, OPEN_EXISTING. Do not create or truncate anything.
  System::Call 'kernel32::CreateFileW(w "$INSTDIR\$0", i 0x40000000, i 0, p 0, i 3, i 0x80, p 0) p .r1 ?e'
  Pop $2
  ${If} $1 != -1
    System::Call 'kernel32::CloseHandle(p r1)'
  ${ElseIf} $2 != 2
  ${AndIf} $2 != 3
    MessageBox MB_OK|MB_ICONSTOP "无法更新 $0：文件正在使用或无法写入。当前版本尚未改动。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
FunctionEnd

!macro CheckAdb FILE KEEP
  Push "${FILE}"
  Call SameAdbFile
  Pop ${KEEP}
  ${If} ${KEEP} != 1
    !insertmacro CheckWritable "runtime\${FILE}"
  ${EndIf}
!macroend

Function SameAdbFile
  Pop $0
  StrCpy $9 0
  ; Read-only handles can compare an ADB executable or DLL already mapped by the service.
  System::Call 'kernel32::CreateFileW(w "$INSTDIR\runtime\$0", i 0x80000000, i 7, p 0, i 3, i 0x80, p 0) p .r1'
  StrCmp $1 "-1" compare_done
  System::Call 'kernel32::CreateFileW(w "$PLUGINSDIR\$0", i 0x80000000, i 7, p 0, i 3, i 0x80, p 0) p .r2'
  StrCmp $2 "-1" close_installed
  System::Alloc 65536
  Pop $3
  System::Alloc 65536
  Pop $4
  StrCmp $3 "0" free_buffers
  StrCmp $4 "0" free_buffers
compare_next:
  System::Call 'kernel32::ReadFile(p r1, p r3, i 65536, *i .r5, p 0) i .r7'
  StrCmp $7 "0" free_buffers
  System::Call 'kernel32::ReadFile(p r2, p r4, i 65536, *i .r6, p 0) i .r7'
  StrCmp $7 "0" free_buffers
  StrCmp $5 $6 0 free_buffers
  StrCmp $5 "0" compare_equal
  System::Call 'ntdll::RtlCompareMemory(p r3, p r4, p r5) p .r8'
  StrCmp $8 $5 compare_next free_buffers
compare_equal:
  StrCpy $9 1
free_buffers:
  System::Free $4
  System::Free $3
  System::Call 'kernel32::CloseHandle(p r2)'
close_installed:
  System::Call 'kernel32::CloseHandle(p r1)'
compare_done:
  Push $9
FunctionEnd

!macro InstallAdb FILE KEEP
  ${If} ${KEEP} != 1
    System::Call 'kernel32::CopyFileW(w "$PLUGINSDIR\${FILE}", w "$INSTDIR\runtime\${FILE}", i 0) i .r0'
    ${If} $0 == 0
      StrCpy $0 "runtime\${FILE}"
      Goto install_failed
    ${EndIf}
  ${EndIf}
!macroend

Section "VR LinkDesk（必选）"
  SectionIn RO
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  ClearErrors
  File "${PAYLOAD}/runtime/adb.exe"
  File "${PAYLOAD}/runtime/AdbWinApi.dll"
  File "${PAYLOAD}/runtime/AdbWinUsbApi.dll"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "无法准备安装文件。当前版本尚未改动。" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  !insertmacro CheckAdb "adb.exe" $KeepAdb
  !insertmacro CheckAdb "AdbWinApi.dll" $KeepAdbApi
  !insertmacro CheckAdb "AdbWinUsbApi.dll" $KeepAdbUsbApi
  !include "${PREFLIGHT}"
  !insertmacro CheckWritable "Uninstall.exe"

  SetOutPath "$INSTDIR"
  ClearErrors
  File /r /x adb.exe /x AdbWinApi.dll /x AdbWinUsbApi.dll "${PAYLOAD}/*"
  StrCpy $0 "应用文件"
  IfErrors install_failed
  !insertmacro InstallAdb "adb.exe" $KeepAdb
  !insertmacro InstallAdb "AdbWinApi.dll" $KeepAdbApi
  !insertmacro InstallAdb "AdbWinUsbApi.dll" $KeepAdbUsbApi
  ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
  ${If} $0 == $INSTDIR
    Delete "$INSTDIR\PICO无线调试.exe"
    Delete "$SMPROGRAMS\PICO 无线调试.lnk"
    Delete "$DESKTOP\PICO 无线调试.lnk"
  ${EndIf}
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  StrCpy $0 "Uninstall.exe"
  IfErrors install_failed
  CreateShortcut "$SMPROGRAMS\VR LinkDesk.lnk" "$INSTDIR\VR LinkDesk.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
  Goto install_done
install_failed:
  MessageBox MB_OK|MB_ICONSTOP "无法写入 $0。安装未完成。" /SD IDOK
  SetErrorLevel 2
  Abort
install_done:
SectionEnd
Section "创建桌面快捷方式"
  CreateShortcut "$DESKTOP\VR LinkDesk.lnk" "$INSTDIR\VR LinkDesk.exe"
SectionEnd
Section "Uninstall"
  Delete "$SMPROGRAMS\VR LinkDesk.lnk"
  Delete "$DESKTOP\VR LinkDesk.lnk"
  !include "${MANIFEST}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${KEY}"
SectionEnd
