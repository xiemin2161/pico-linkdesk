#define COBJMACROS
#include <windows.h>
#include <shellapi.h>
#include <shobjidl.h>
#include <propsys.h>
#include <initguid.h>
#include <propkey.h>

static WCHAR app_id[] = L"VRLinkDesk.Desktop";

static HRESULT register_shortcut(PCWSTR path) {
    HRESULT result = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (FAILED(result)) return result;

    IShellLinkW *link = NULL;
    IPersistFile *file = NULL;
    IPropertyStore *properties = NULL;
    PROPVARIANT value = {0};
    value.vt = VT_LPWSTR;
    value.pwszVal = app_id;
    result = CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER,
                              &IID_IShellLinkW, (void **)&link);
    if (SUCCEEDED(result))
        result = IShellLinkW_QueryInterface(link, &IID_IPersistFile, (void **)&file);
    if (SUCCEEDED(result))
        result = IPersistFile_Load(file, path, STGM_READWRITE);
    if (SUCCEEDED(result))
        result = IShellLinkW_QueryInterface(link, &IID_IPropertyStore, (void **)&properties);
    if (SUCCEEDED(result))
        result = IPropertyStore_SetValue(properties, &PKEY_AppUserModel_ID, &value);
    if (SUCCEEDED(result))
        result = IPersistFile_Save(file, path, TRUE);
    if (properties) IPropertyStore_Release(properties);
    if (file) IPersistFile_Release(file);
    if (link) IShellLinkW_Release(link);
    CoUninitialize();
    return result;
}

int WINAPI WinMain(HINSTANCE h, HINSTANCE prev, LPSTR args, int show) {
    int argc;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argv && argc == 3 && !lstrcmpW(argv[1], L"--register-shortcut")) {
        HRESULT result = register_shortcut(argv[2]);
        LocalFree(argv);
        return FAILED(result) ? 1 : 0;
    }
    BOOL login_start = argv && argc == 2 && !lstrcmpW(argv[1], L"--login-start");
    if (argv) LocalFree(argv);
    SetCurrentProcessExplicitAppUserModelID(app_id);
    WCHAR path[32768], command[64] = L"pythonw.exe -B start.py";
    if (login_start) lstrcatW(command, L" --login-start");
    DWORD n = GetModuleFileNameW(NULL, path, 32768);
    if (!n || n >= 32740) return 1;
    while (n && path[n-1] != L'\\') --n;
    path[n] = 0;
    lstrcatW(path, L"runtime");
    WCHAR exe[32768];
    lstrcpyW(exe, path);
    lstrcatW(exe, L"\\pythonw.exe");
    STARTUPINFOW si = {sizeof(si)};
    PROCESS_INFORMATION pi = {0};
    if (!CreateProcessW(exe,command,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,path,&si,&pi)) {
        if (!login_start)
            MessageBoxW(NULL,L"请重新安装 VR LinkDesk。",L"VR LinkDesk",MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
