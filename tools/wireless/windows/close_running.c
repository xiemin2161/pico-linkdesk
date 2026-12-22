#include <windows.h>
#include <commctrl.h>
#include <shellapi.h>
#include <tlhelp32.h>
#include <wchar.h>

#define PROCESS_LIMIT 32
#define PATH_LIMIT 32768

static WCHAR app_path[PATH_LIMIT], python_path[PATH_LIMIT];

typedef struct {
    DWORD id;
    BOOL sent;
} CloseRequest;

static BOOL CALLBACK close_main_window(HWND window, LPARAM data) {
    CloseRequest *request = (CloseRequest *)data;
    DWORD id;
    WCHAR title[128];
    const WCHAR prefix[] = L"VR LinkDesk";
    GetWindowThreadProcessId(window, &id);
    if (id != request->id || GetWindow(window, GW_OWNER))
        return TRUE;
    if (!GetWindowTextW(window, title, ARRAYSIZE(title)) ||
        wcsncmp(title, prefix, ARRAYSIZE(prefix) - 1) != 0 ||
        (title[ARRAYSIZE(prefix) - 1] != L' ' && title[ARRAYSIZE(prefix) - 1] != L'\0'))
        return TRUE;
    BOOL marked = SetPropW(window, L"VRLinkDesk.UpgradeExit", (HANDLE)(UINT_PTR)1);
    request->sent = PostMessageW(window, WM_CLOSE, 0, 0);
    if (marked && !request->sent) RemovePropW(window, L"VRLinkDesk.UpgradeExit");
    return !request->sent;
}

static int running_processes(HANDLE *processes, DWORD *ids) {
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) return -1;
    PROCESSENTRY32W entry = {sizeof(entry)};
    if (!Process32FirstW(snapshot, &entry)) {
        CloseHandle(snapshot);
        return -1;
    }
    int count = 0;
    do {
        if (lstrcmpiW(entry.szExeFile, L"pythonw.exe") != 0 &&
            lstrcmpiW(entry.szExeFile, L"VR LinkDesk.exe") != 0)
            continue;
        HANDLE process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, entry.th32ProcessID);
        if (!process) continue;
        WCHAR image[PATH_LIMIT];
        DWORD length = ARRAYSIZE(image);
        BOOL target = QueryFullProcessImageNameW(process, 0, image, &length) &&
                      (lstrcmpiW(image, app_path) == 0 || lstrcmpiW(image, python_path) == 0);
        if (!target || WaitForSingleObject(process, 0) == WAIT_OBJECT_0) {
            CloseHandle(process);
            continue;
        }
        if (count == PROCESS_LIMIT) {
            CloseHandle(process);
            for (int i = 0; i < count; ++i) CloseHandle(processes[i]);
            count = -1;
            break;
        }
        processes[count] = process;
        ids[count++] = entry.th32ProcessID;
    } while (Process32NextW(snapshot, &entry));
    CloseHandle(snapshot);
    return count;
}

static BOOL confirm_close(HWND owner) {
    const TASKDIALOG_BUTTON actions[] = {{IDYES, L"退出并继续升级"}, {IDCANCEL, L"取消"}};
    TASKDIALOGCONFIG dialog = {sizeof(dialog)};
    dialog.hwndParent = owner;
    dialog.dwFlags = TDF_ALLOW_DIALOG_CANCELLATION | TDF_POSITION_RELATIVE_TO_WINDOW;
    dialog.pszWindowTitle = L"VR LinkDesk 升级";
    dialog.pszMainInstruction = L"VR LinkDesk 正在运行";
    dialog.pszContent = L"请先保存正在处理的任务。安装程序会请求软件退出，确认退出后再升级。";
    dialog.pszMainIcon = TD_INFORMATION_ICON;
    dialog.cButtons = ARRAYSIZE(actions);
    dialog.pButtons = actions;
    dialog.nDefaultButton = IDCANCEL;
    int result = IDCANCEL;
    HMODULE controls = LoadLibraryExW(L"comctl32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    typedef HRESULT (WINAPI *ShowTaskDialog)(const TASKDIALOGCONFIG *, int *, int *, BOOL *);
    ShowTaskDialog show = controls ? (ShowTaskDialog)GetProcAddress(controls, "TaskDialogIndirect") : NULL;
    HRESULT shown = show ? show(&dialog, &result, NULL, NULL) : E_NOTIMPL;
    if (controls) FreeLibrary(controls);
    if (SUCCEEDED(shown))
        return result == IDYES;
    return MessageBoxW(owner, L"VR LinkDesk 正在运行。请选择「是」退出并继续升级，或选择「否」取消。"
                              L"请先保存正在处理的任务。", L"VR LinkDesk 升级",
                       MB_YESNO | MB_ICONINFORMATION | MB_DEFBUTTON2) == IDYES;
}

int WINAPI WinMain(HINSTANCE module, HINSTANCE previous, LPSTR command, int show) {
    int argc;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return 2;
    DWORD length = argc == 4 ? GetFullPathNameW(argv[1], ARRAYSIZE(app_path), app_path, NULL) : 0;
    if (!length || length >= ARRAYSIZE(app_path) - 32) {
        LocalFree(argv);
        return 2;
    }
    HWND owner = (HWND)(UINT_PTR)_wcstoui64(argv[2], NULL, 10);
    BOOL silent = lstrcmpW(argv[3], L"silent") == 0;
    LocalFree(argv);
    if (app_path[length - 1] != L'\\') lstrcatW(app_path, L"\\");
    lstrcpyW(python_path, app_path);
    lstrcatW(python_path, L"runtime\\pythonw.exe");
    lstrcatW(app_path, L"VR LinkDesk.exe");

    DWORD requested[PROCESS_LIMIT] = {0};
    int requested_count = 0;
    ULONGLONG deadline = 0;
    do {
        HANDLE processes[PROCESS_LIMIT];
        DWORD ids[PROCESS_LIMIT];
        int count = running_processes(processes, ids);
        if (count <= 0) return count == 0 ? 0 : 2;
        if (!deadline) {
            for (int i = 0; i < count; ++i) CloseHandle(processes[i]);
            if (silent || !confirm_close(owner)) return 1;
            deadline = GetTickCount64() + 30000;
            continue;
        }
        for (int i = 0; i < count; ++i) {
            int seen = 0;
            while (seen < requested_count && requested[seen] != ids[i]) ++seen;
            if (seen == requested_count && requested_count < PROCESS_LIMIT &&
                WaitForSingleObject(processes[i], 0) == WAIT_TIMEOUT) {
                CloseRequest request = {ids[i], FALSE};
                EnumWindows(close_main_window, (LPARAM)&request);
                if (request.sent) requested[requested_count++] = ids[i];
            }
            CloseHandle(processes[i]);
        }
        Sleep(250);
    } while (GetTickCount64() < deadline);
    return 2;
}
