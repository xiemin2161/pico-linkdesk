#include <windows.h>

int WINAPI WinMain(HINSTANCE h, HINSTANCE prev, LPSTR args, int show) {
    WCHAR path[32768], command[] = L"pythonw.exe -B start.py";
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
        MessageBoxW(NULL,L"请完整解压压缩包，保留 runtime 文件夹后再打开。",L"PICO 无线调试",MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
