// KotOR: Unscripted — Native Win32 C++17 Self-Unpacking Setup & Daily Launcher
// Copyright (C) 2026 KennyG1990 — Licensed under GPL-3.0-or-later.
//
// Operates in two modes from a single zero-DLL, zero-UAC executable:
//   1. Self-Unpacking Installer Mode (`KotOR-Unscripted-Setup-<ver>.exe`):
//      Detects the appended `[zip_offset][zip_size]["KOTORUNS"]` trailer, auto-detects any existing installation
//      (HKCU saved path -> Desktop shortcut target -> own folder -> AppData\Programs -> fixed drive scan), shows an
//      Old Republic dark-mode Win32 destination picker, extracts & CRC-32 verifies every file in place without
//      touching user saves or local game copies, persists InstallDir in HKCU, optionally creates/updates a Desktop
//      shortcut (`IShellLinkW`), and launches the installed deck.
//      Supports `--unpack-to "<dir>" [--no-launch] [--save-install-dir]`, `--detect-to "<file>"`,
//      `--preview-bmp "<bmp>"`, `--reg-subkey "<subkey>"`, `--lnk-path "<lnk>"`, `--no-drive-scan`.
//   2. Installed Daily Launcher Mode (`KotOR Unscripted.exe` inside the unpacked folder):
//      Persists its own folder to HKCU and spawns bundled `python\python.exe tools\launcher.py` cleanly.

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX

#include <windows.h>
#include <commctrl.h>
#include <cwchar>
#include <dwmapi.h>
#include <objbase.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <tlhelp32.h>

#include <algorithm>
#include <atomic>
#include <cctype>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "inflate_zip.hpp"

#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "comctl32.lib")
#pragma comment(lib, "dwmapi.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "shell32.lib")

namespace fs = std::filesystem;

namespace {

constexpr UINT WM_UNPACK_PROGRESS = WM_APP + 10;
constexpr UINT WM_UNPACK_FINISHED = WM_APP + 11;

constexpr int IDC_PATH_EDIT    = 1001;
constexpr int IDC_BROWSE_BTN   = 1002;
constexpr int IDC_SHORTCUT_CHK = 1003;
constexpr int IDC_INSTALL_BTN  = 1004;
constexpr int IDC_PROGRESS_BAR = 1005;
constexpr int IDC_SHORTCUT_LBL = 1006;

constexpr wchar_t kDefaultRegSubkey[] = L"Software\\KotOR Unscripted";
constexpr wchar_t kRegValueInstallDir[] = L"InstallDir";

struct CliOptions {
    fs::path unpack_target;
    bool no_launch = false;
    bool save_install_dir = false;
    bool no_drive_scan = false;
    bool stop_running = false;
    std::wstring reg_subkey = kDefaultRegSubkey;
    fs::path lnk_override;
    fs::path detect_out;
    fs::path preview_bmp_out;
    int delay_ms = 0;
};

struct RunningProc {
    DWORD pid = 0;
    std::wstring exe_name;
    fs::path full_path;
};

struct InstallDetection {
    fs::path path;
    bool existing = false;
    std::wstring source;
};

std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    std::wstring out(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), n);
    return out;
}

std::string wide_to_utf8(const std::wstring& w) {
    if (w.empty()) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
    std::string out(n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), out.data(), n, nullptr, nullptr);
    return out;
}

fs::path self_exe_path() {
    std::wstring buf(4096, L'\0');
    DWORD len = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size()));
    buf.resize(len);
    return fs::path(buf);
}

fs::path default_install_dir() {
    PWSTR local_app = nullptr;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, 0, nullptr, &local_app)) && local_app) {
        fs::path p = fs::path(local_app) / L"Programs" / L"KotOR Unscripted";
        CoTaskMemFree(local_app);
        return p;
    }
    return fs::current_path() / L"KotOR Unscripted";
}

fs::path default_desktop_lnk_path() {
    PWSTR desktop_raw = nullptr;
    if (FAILED(SHGetKnownFolderPath(FOLDERID_Desktop, 0, nullptr, &desktop_raw)) || !desktop_raw) {
        return {};
    }
    fs::path lnk = fs::path(desktop_raw) / L"KotOR Unscripted.lnk";
    CoTaskMemFree(desktop_raw);
    return lnk;
}

bool is_valid_install_dir(const fs::path& dir) {
    if (dir.empty()) return false;
    std::error_code ec;
    if (!fs::is_directory(dir, ec)) return false;
    if (fs::is_regular_file(dir / L"tools" / L"launcher.py", ec)) {
        return true;
    }
    if (fs::is_regular_file(dir / L"KotOR Unscripted.exe", ec)
        && fs::is_regular_file(dir / L"build-version.json", ec)) {
        return true;
    }
    return false;
}

fs::path read_saved_install_dir(const std::wstring& reg_subkey) {
    HKEY hk = nullptr;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, reg_subkey.c_str(), 0, KEY_READ, &hk) != ERROR_SUCCESS) {
        return {};
    }
    DWORD type = 0;
    DWORD bytes = 0;
    fs::path out;
    if (RegQueryValueExW(hk, kRegValueInstallDir, nullptr, &type, nullptr, &bytes) == ERROR_SUCCESS
        && (type == REG_SZ || type == REG_EXPAND_SZ)
        && bytes >= sizeof(wchar_t) && bytes < 65536) {
        std::wstring buf(bytes / sizeof(wchar_t) + 1, L'\0');
        DWORD actual = bytes;
        if (RegQueryValueExW(hk, kRegValueInstallDir, nullptr, &type, reinterpret_cast<LPBYTE>(buf.data()), &actual) == ERROR_SUCCESS) {
            size_t len = wcsnlen(buf.c_str(), buf.size());
            buf.resize(len);
            if (!buf.empty()) {
                out = fs::path(buf);
            }
        }
    }
    RegCloseKey(hk);
    return out;
}

bool write_saved_install_dir(const std::wstring& reg_subkey, const fs::path& dir) {
    if (dir.empty() || reg_subkey.empty()) return false;
    std::wstring clean = dir.lexically_normal().wstring();
    while (clean.size() > 3 && (clean.back() == L'\\' || clean.back() == L'/')) {
        clean.pop_back();
    }
    HKEY hk = nullptr;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, reg_subkey.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &hk, nullptr) != ERROR_SUCCESS) {
        return false;
    }
    DWORD bytes = static_cast<DWORD>((clean.size() + 1) * sizeof(wchar_t));
    LONG rc = RegSetValueExW(hk, kRegValueInstallDir, 0, REG_SZ, reinterpret_cast<const BYTE*>(clean.c_str()), bytes);
    RegCloseKey(hk);
    return rc == ERROR_SUCCESS;
}

fs::path resolve_shortcut_install_dir(const fs::path& lnk_path) {
    std::error_code ec;
    if (lnk_path.empty() || !fs::is_regular_file(lnk_path, ec)) return {};

    IShellLinkW* psl = nullptr;
    if (FAILED(CoCreateInstance(CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&psl))) || !psl) {
        return {};
    }
    IPersistFile* ppf = nullptr;
    fs::path found;
    if (SUCCEEDED(psl->QueryInterface(IID_PPV_ARGS(&ppf))) && ppf) {
        if (SUCCEEDED(ppf->Load(lnk_path.c_str(), STGM_READ))) {
            wchar_t wd[2048]{};
            if (SUCCEEDED(psl->GetWorkingDirectory(wd, 2048)) && wd[0] != L'\0') {
                fs::path cand(wd);
                if (is_valid_install_dir(cand)) {
                    found = cand;
                }
            }
            if (found.empty()) {
                wchar_t target[2048]{};
                if (SUCCEEDED(psl->GetPath(target, 2048, nullptr, SLGP_RAWPATH)) && target[0] != L'\0') {
                    fs::path parent = fs::path(target).parent_path();
                    if (is_valid_install_dir(parent)) {
                        found = parent;
                    }
                }
            }
        }
        ppf->Release();
    }
    psl->Release();
    return found;
}

fs::path scan_fixed_drives_for_install() {
    DWORD mask = GetLogicalDrives();
    for (int i = 0; i < 26; ++i) {
        if ((mask & (1u << i)) == 0) continue;
        wchar_t letter = static_cast<wchar_t>(L'A' + i);
        std::wstring root_str;
        root_str.push_back(letter);
        root_str += L":\\";
        if (GetDriveTypeW(root_str.c_str()) != DRIVE_FIXED) continue;
        fs::path drive_root(root_str);
        const fs::path candidates[] = {
            drive_root / L"Games" / L"KotOR Unscripted",
            drive_root / L"Games" / L"KoToR Unscripted",
            drive_root / L"KotOR Unscripted",
            drive_root / L"KoToR Unscripted",
        };
        for (const auto& cand : candidates) {
            if (is_valid_install_dir(cand)) {
                return cand;
            }
        }
    }
    return {};
}

InstallDetection detect_install_dir(const fs::path& self_path, const CliOptions& opts) {
    fs::path reg_dir = read_saved_install_dir(opts.reg_subkey);
    if (is_valid_install_dir(reg_dir)) {
        return {reg_dir, true, L"saved install location"};
    }

    fs::path lnk_path = opts.lnk_override.empty() ? default_desktop_lnk_path() : opts.lnk_override;
    fs::path lnk_dir = resolve_shortcut_install_dir(lnk_path);
    if (is_valid_install_dir(lnk_dir)) {
        return {lnk_dir, true, L"Desktop shortcut"};
    }

    fs::path own_parent = self_path.parent_path();
    if (is_valid_install_dir(own_parent)) {
        return {own_parent, true, L"current folder"};
    }

    fs::path def_dir = default_install_dir();
    if (is_valid_install_dir(def_dir)) {
        return {def_dir, true, L"AppData folder"};
    }

    if (!opts.no_drive_scan) {
        fs::path scanned = scan_fixed_drives_for_install();
        if (is_valid_install_dir(scanned)) {
            return {scanned, true, L"drive scan"};
        }
    }

    return {def_dir, false, L""};
}

bool create_desktop_lnk(const fs::path& target_exe, const fs::path& work_dir, const fs::path& lnk_override) {
    fs::path lnk_path = lnk_override.empty() ? default_desktop_lnk_path() : lnk_override;
    if (lnk_path.empty()) return false;
    std::error_code ec;
    if (!lnk_path.parent_path().empty()) {
        fs::create_directories(lnk_path.parent_path(), ec);
    }

    IShellLinkW* psl = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&psl));
    if (FAILED(hr) || !psl) return false;

    psl->SetPath(target_exe.c_str());
    psl->SetWorkingDirectory(work_dir.c_str());
    psl->SetDescription(L"Launch KotOR: Unscripted Setup, AI Verifier & Game");
    psl->SetIconLocation(target_exe.c_str(), 0);

    IPersistFile* ppf = nullptr;
    hr = psl->QueryInterface(IID_PPV_ARGS(&ppf));
    bool ok = false;
    if (SUCCEEDED(hr) && ppf) {
        ok = SUCCEEDED(ppf->Save(lnk_path.c_str(), TRUE));
        ppf->Release();
    }
    psl->Release();
    return ok;
}

std::wstring pick_folder_com(HWND owner, const std::wstring& initial) {
    IFileOpenDialog* dlg = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_FileOpenDialog, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&dlg));
    if (FAILED(hr) || !dlg) return L"";

    DWORD opts = 0;
    if (SUCCEEDED(dlg->GetOptions(&opts))) {
        dlg->SetOptions(opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM);
    }
    dlg->SetTitle(L"Choose where to unpack KotOR: Unscripted");

    if (!initial.empty()) {
        fs::path try_dir(initial);
        while (!try_dir.empty() && !fs::exists(try_dir)) {
            if (try_dir == try_dir.parent_path()) break;
            try_dir = try_dir.parent_path();
        }
        if (!try_dir.empty() && fs::exists(try_dir)) {
            IShellItem* folder_item = nullptr;
            if (SUCCEEDED(SHCreateItemFromParsingName(try_dir.c_str(), nullptr, IID_PPV_ARGS(&folder_item)))) {
                dlg->SetFolder(folder_item);
                folder_item->Release();
            }
        }
    }

    std::wstring selected;
    if (SUCCEEDED(dlg->Show(owner))) {
        IShellItem* item = nullptr;
        if (SUCCEEDED(dlg->GetResult(&item)) && item) {
            PWSTR psz = nullptr;
            if (SUCCEEDED(item->GetDisplayName(SIGDN_FILESYSPATH, &psz)) && psz) {
                selected = psz;
                CoTaskMemFree(psz);
            }
            item->Release();
        }
    }
    dlg->Release();
    return selected;
}

void write_stripped_launcher_if_needed(const fs::path& self_path, uint64_t stub_size, const fs::path& dest_dir) {
    fs::path out_exe = dest_dir / L"KotOR Unscripted.exe";
    if (fs::is_regular_file(out_exe)) return;
    std::ifstream in(self_path, std::ios::binary);
    if (!in) return;
    std::vector<char> buf(static_cast<size_t>(stub_size));
    in.read(buf.data(), static_cast<std::streamsize>(stub_size));
    std::ofstream out(out_exe, std::ios::binary | std::ios::trunc);
    if (out) {
        out.write(buf.data(), static_cast<std::streamsize>(buf.size()));
    }
}

bool launch_installed_deck(const fs::path& root_dir, std::wstring& err_out) {
    fs::path launcher_script = root_dir / L"tools" / L"launcher.py";
    if (!fs::is_regular_file(launcher_script)) {
        err_out = L"tools\\launcher.py was not found next to KotOR Unscripted.exe.";
        return false;
    }

    fs::path bundled_py = root_dir / L"python" / L"python.exe";
    std::wstring cmdline;
    if (fs::is_regular_file(bundled_py)) {
        cmdline = L"\"" + bundled_py.wstring() + L"\" \"" + launcher_script.wstring() + L"\"";
    } else {
        cmdline = L"python.exe \"" + launcher_script.wstring() + L"\"";
    }

    STARTUPINFOW si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> mutable_cmd(cmdline.begin(), cmdline.end());
    mutable_cmd.push_back(L'\0');

    BOOL ok = CreateProcessW(
        nullptr,
        mutable_cmd.data(),
        nullptr,
        nullptr,
        FALSE,
        CREATE_NO_WINDOW,
        nullptr,
        root_dir.c_str(),
        &si,
        &pi
    );
    if (!ok) {
        err_out = L"Could not start Python to open the KotOR: Unscripted Launcher (Win32 error "
                  + std::to_wstring(GetLastError()) + L").";
        return false;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
}

std::wstring normalize_dir_for_prefix(const fs::path& p) {
    std::error_code ec;
    fs::path canon = fs::weakly_canonical(p, ec);
    std::wstring s = (ec ? p.lexically_normal() : canon).wstring();
    while (s.size() > 3 && (s.back() == L'\\' || s.back() == L'/')) {
        s.pop_back();
    }
    return s;
}

bool path_is_inside_dir(const fs::path& candidate, const fs::path& dir) {
    if (candidate.empty() || dir.empty()) return false;
    std::wstring c = normalize_dir_for_prefix(candidate);
    std::wstring d = normalize_dir_for_prefix(dir);
    if (c.size() < d.size()) return false;
    if (_wcsnicmp(c.c_str(), d.c_str(), d.size()) != 0) return false;
    if (c.size() == d.size()) return true;
    return c[d.size()] == L'\\' || c[d.size()] == L'/';
}

DWORD read_launcher_server_pid(const fs::path& dest_dir) {
    fs::path json_path = dest_dir / L"local" / L"player2" / L"launcher-server.json";
    std::error_code ec;
    if (!fs::is_regular_file(json_path, ec)) return 0;
    std::ifstream f(json_path, std::ios::binary);
    if (!f) return 0;
    std::string content((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    size_t pos = content.find("\"pid\"");
    if (pos == std::string::npos) return 0;
    pos = content.find(':', pos + 5);
    if (pos == std::string::npos) return 0;
    ++pos;
    while (pos < content.size() && !std::isdigit(static_cast<unsigned char>(content[pos]))) {
        if (content[pos] == '-' || !std::isspace(static_cast<unsigned char>(content[pos]))) return 0;
        ++pos;
    }
    unsigned long val = 0;
    while (pos < content.size() && std::isdigit(static_cast<unsigned char>(content[pos]))) {
        val = val * 10ul + static_cast<unsigned long>(content[pos] - '0');
        ++pos;
    }
    return static_cast<DWORD>(val);
}

std::vector<RunningProc> find_processes_in_dir(const fs::path& dest_dir) {
    std::vector<RunningProc> found;
    DWORD self_pid = GetCurrentProcessId();
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return found;

    PROCESSENTRY32W pe{};
    pe.dwSize = sizeof(pe);
    if (Process32FirstW(snap, &pe)) {
        do {
            if (pe.th32ProcessID == 0 || pe.th32ProcessID == self_pid) continue;
            HANDLE hp = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pe.th32ProcessID);
            if (!hp) continue;
            std::wstring img(2048, L'\0');
            DWORD len = static_cast<DWORD>(img.size());
            BOOL ok = QueryFullProcessImageNameW(hp, 0, img.data(), &len);
            CloseHandle(hp);
            if (!ok || len == 0) continue;
            img.resize(len);
            fs::path full_p(img);
            if (path_is_inside_dir(full_p, dest_dir)) {
                found.push_back(RunningProc{pe.th32ProcessID, pe.szExeFile, full_p});
            }
        } while (Process32NextW(snap, &pe));
    }
    CloseHandle(snap);
    return found;
}

bool stop_processes_in_dir(const fs::path& dest_dir, HWND owner, bool interactive) {
    auto procs = find_processes_in_dir(dest_dir);
    if (procs.empty()) return true;

    DWORD launcher_pid = read_launcher_server_pid(dest_dir);
    bool only_orphan_launcher = (procs.size() == 1 && launcher_pid != 0 && procs[0].pid == launcher_pid
                                 && _wcsicmp(procs[0].exe_name.c_str(), L"python.exe") == 0);

    if (interactive && !only_orphan_launcher) {
        std::wstring names;
        std::vector<std::wstring> seen;
        for (const auto& pr : procs) {
            if (std::find(seen.begin(), seen.end(), pr.exe_name) == seen.end()) {
                seen.push_back(pr.exe_name);
                if (!names.empty()) names += L", ";
                names += pr.exe_name;
            }
        }
        std::wstring msg = L"KotOR: Unscripted is currently running inside this folder (" + names
                           + L").\n\nClose it now so the update can finish cleanly?";
        int choice = MessageBoxW(owner, msg.c_str(), L"KotOR: Unscripted — Close Running App", MB_YESNO | MB_ICONQUESTION);
        if (choice != IDYES) {
            return false;
        }
    }

    // Signal dedicated server graceful stop if present
    std::error_code ec;
    fs::path sbx_dir = dest_dir / L"local" / L"sandbox-server";
    if (fs::is_directory(sbx_dir, ec)) {
        std::ofstream stop_f(sbx_dir / L"stop-server", std::ios::binary | std::ios::trunc);
        (void)stop_f;
    }

    DWORD start_ms = GetTickCount();
    while ((GetTickCount() - start_ms) < 1500) {
        procs = find_processes_in_dir(dest_dir);
        if (procs.empty()) {
            Sleep(150);
            return true;
        }
        Sleep(100);
    }

    for (const auto& pr : procs) {
        HANDLE hp = OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, FALSE, pr.pid);
        if (hp) {
            TerminateProcess(hp, 0);
            WaitForSingleObject(hp, 3000);
            CloseHandle(hp);
        }
    }
    Sleep(200);
    return true;
}

void cleanup_stale_background_launcher(const fs::path& install_root) {
    DWORD old_pid = read_launcher_server_pid(install_root);
    if (old_pid == 0 || old_pid == GetCurrentProcessId()) return;
    for (const auto& pr : find_processes_in_dir(install_root)) {
        if (pr.pid == old_pid && _wcsicmp(pr.exe_name.c_str(), L"python.exe") == 0) {
            HANDLE hp = OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, FALSE, pr.pid);
            if (hp) {
                TerminateProcess(hp, 0);
                WaitForSingleObject(hp, 2000);
                CloseHandle(hp);
            }
            break;
        }
    }
}

bool save_hwnd_to_bmp24(HWND hwnd, const fs::path& out_bmp) {
    RECT rc{};
    if (!GetWindowRect(hwnd, &rc)) return false;
    int width = rc.right - rc.left;
    int height = rc.bottom - rc.top;
    if (width <= 0 || height <= 0) return false;

    HDC screen_dc = GetDC(nullptr);
    HDC mem_dc = CreateCompatibleDC(screen_dc);
    BITMAPINFO bmi{};
    bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    bmi.bmiHeader.biWidth = width;
    bmi.bmiHeader.biHeight = height; // bottom-up standard BMP
    bmi.bmiHeader.biPlanes = 1;
    bmi.bmiHeader.biBitCount = 24;
    bmi.bmiHeader.biCompression = BI_RGB;

    void* bits = nullptr;
    HBITMAP dib = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &bits, nullptr, 0);
    if (!dib || !bits) {
        if (dib) DeleteObject(dib);
        DeleteDC(mem_dc);
        ReleaseDC(nullptr, screen_dc);
        return false;
    }
    HGDIOBJ old_bmp = SelectObject(mem_dc, dib);
    SendMessageW(
        hwnd,
        WM_PRINT,
        reinterpret_cast<WPARAM>(mem_dc),
        PRF_NONCLIENT | PRF_CLIENT | PRF_ERASEBKGND | PRF_CHILDREN | PRF_OWNED
    );
    GdiFlush();
    BOOL captured = TRUE;

    bool wrote = false;
    if (captured) {
        DWORD stride = static_cast<DWORD>(((width * 3 + 3) / 4) * 4);
        DWORD img_size = stride * static_cast<DWORD>(height);
        BITMAPFILEHEADER bfh{};
        bfh.bfType = 0x4D42; // 'BM'
        bfh.bfOffBits = sizeof(BITMAPFILEHEADER) + sizeof(BITMAPINFOHEADER);
        bfh.bfSize = bfh.bfOffBits + img_size;
        bmi.bmiHeader.biSizeImage = img_size;

        std::error_code ec;
        if (!out_bmp.parent_path().empty()) {
            fs::create_directories(out_bmp.parent_path(), ec);
        }
        std::ofstream out(out_bmp, std::ios::binary | std::ios::trunc);
        if (out) {
            out.write(reinterpret_cast<const char*>(&bfh), sizeof(bfh));
            out.write(reinterpret_cast<const char*>(&bmi.bmiHeader), sizeof(BITMAPINFOHEADER));
            out.write(reinterpret_cast<const char*>(bits), static_cast<std::streamsize>(img_size));
            wrote = static_cast<bool>(out);
        }
    }

    SelectObject(mem_dc, old_bmp);
    DeleteObject(dib);
    DeleteDC(mem_dc);
    ReleaseDC(nullptr, screen_dc);
    return wrote;
}

// GUI State for Self-Unpacking Setup Window
struct SetupUiState {
    fs::path exe_path;
    unscripted_zip::TrailerInfo trailer;
    CliOptions opts;
    InstallDetection detected;
    HWND hwnd = nullptr;
    HWND edit_path = nullptr;
    HWND btn_browse = nullptr;
    HWND chk_shortcut = nullptr;
    HWND lbl_shortcut = nullptr;
    HWND btn_install = nullptr;
    HWND progress = nullptr;
    HFONT font_title = nullptr;
    HFONT font_sub = nullptr;
    HFONT font_ui = nullptr;
    HBRUSH bg_brush = nullptr;
    HBRUSH edit_brush = nullptr;

    std::mutex mu;
    std::wstring status_line = L"Ready to install standalone mod engine, Python 3.12 runtime, and Unified Launcher.";
    bool unpacking = false;
    std::wstring unpack_error;
    fs::path chosen_dest;
    bool make_shortcut = true;
};

int scale_dpi(int px, UINT dpi) {
    return MulDiv(px, static_cast<int>(dpi), 96);
}

void refresh_mode_for_current_path(SetupUiState* st) {
    if (!st || !st->edit_path || !st->btn_install || st->unpacking) return;
    wchar_t buf[2048]{};
    GetWindowTextW(st->edit_path, buf, 2048);
    fs::path cur(buf);
    bool is_update = is_valid_install_dir(cur);

    std::wstring new_status;
    if (is_update) {
        std::error_code ec;
        bool same_as_detected = st->detected.existing
                                && !st->detected.source.empty()
                                && cur.lexically_normal() == st->detected.path.lexically_normal();
        if (same_as_detected) {
            new_status = L"Existing install found (" + st->detected.source + L") \u2014 saves & game data preserved.";
        } else {
            new_status = L"Existing install found \u2014 updates in place; saves & game data preserved.";
        }
    } else {
        new_status = L"Ready to install standalone mod engine, Python 3.12 runtime, and Unified Launcher.";
    }

    {
        std::lock_guard<std::mutex> lk(st->mu);
        st->status_line = new_status;
    }

    SetWindowTextW(
        st->btn_install,
        is_update ? L"Update && Launch KotOR: Unscripted" : L"Install && Launch KotOR: Unscripted"
    );

    if (st->hwnd) {
        UINT dpi = GetDpiForWindow(st->hwnd);
        RECT rc;
        GetClientRect(st->hwnd, &rc);
        RECT r_stat{scale_dpi(24, dpi), scale_dpi(242, dpi), rc.right - scale_dpi(24, dpi), scale_dpi(280, dpi)};
        InvalidateRect(st->hwnd, &r_stat, FALSE);
    }
}

void paint_setup_client(HWND hwnd, HDC hdc, SetupUiState* st) {
    if (!st) return;
    UINT dpi = GetDpiForWindow(hwnd);
    RECT rc;
    GetClientRect(hwnd, &rc);
    FillRect(hdc, &rc, st->bg_brush);

    // Top Gold Accent Rule
    RECT gold_bar{0, 0, rc.right, scale_dpi(4, dpi)};
    HBRUSH gold_brush = CreateSolidBrush(RGB(235, 184, 86));
    FillRect(hdc, &gold_bar, gold_brush);
    DeleteObject(gold_brush);

    SetBkMode(hdc, TRANSPARENT);

    SelectObject(hdc, st->font_sub);
    SetTextColor(hdc, RGB(58, 212, 247));
    RECT r_kicker{scale_dpi(28, dpi), scale_dpi(20, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(40, dpi)};
    DrawTextW(hdc, L"OLD REPUBLIC STANDALONE MOD INSTALLER • ZERO ADMIN REQUIRED", -1, &r_kicker, DT_LEFT | DT_SINGLELINE | DT_NOPREFIX);

    SelectObject(hdc, st->font_title);
    SetTextColor(hdc, RGB(235, 184, 86));
    RECT r_title{scale_dpi(28, dpi), scale_dpi(40, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(74, dpi)};
    DrawTextW(hdc, L"KOTOR: UNSCRIPTED — SETUP", -1, &r_title, DT_LEFT | DT_SINGLELINE | DT_NOPREFIX);

    SelectObject(hdc, st->font_ui);
    SetTextColor(hdc, RGB(166, 184, 212));
    RECT r_desc{scale_dpi(28, dpi), scale_dpi(72, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(110, dpi)};
    DrawTextW(hdc, L"Choose a folder for KotOR: Unscripted. Your Steam or GOG Knights of the Old Republic folder is never modified.", -1, &r_desc, DT_LEFT | DT_WORDBREAK | DT_NOPREFIX);

    SelectObject(hdc, st->font_sub);
    SetTextColor(hdc, RGB(235, 184, 86));
    RECT r_lbl{scale_dpi(28, dpi), scale_dpi(114, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(134, dpi)};
    DrawTextW(hdc, L"Standalone Destination Folder:", -1, &r_lbl, DT_LEFT | DT_SINGLELINE | DT_NOPREFIX);

    std::wstring status_copy;
    {
        std::lock_guard<std::mutex> lk(st->mu);
        status_copy = st->status_line;
    }
    SelectObject(hdc, st->font_ui);
    SetTextColor(hdc, RGB(190, 208, 235));
    RECT r_stat{scale_dpi(28, dpi), scale_dpi(246, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(276, dpi)};
    DrawTextW(hdc, status_copy.c_str(), -1, &r_stat, DT_LEFT | DT_SINGLELINE | DT_PATH_ELLIPSIS | DT_NOPREFIX);
}

LRESULT CALLBACK SetupWndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    auto* st = reinterpret_cast<SetupUiState*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));

    switch (msg) {
    case WM_CREATE: {
        auto* cs = reinterpret_cast<CREATESTRUCTW*>(lParam);
        st = reinterpret_cast<SetupUiState*>(cs->lpCreateParams);
        st->hwnd = hwnd;
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(st));

        BOOL dark = TRUE;
        DwmSetWindowAttribute(hwnd, 20 /* DWMWA_USE_IMMERSIVE_DARK_MODE */, &dark, sizeof(dark));

        UINT dpi = GetDpiForWindow(hwnd);
        st->font_title = CreateFontW(-scale_dpi(21, dpi), 0, 0, 0, FW_EXTRABOLD, FALSE, FALSE, FALSE,
                                     DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                                     CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");
        st->font_sub   = CreateFontW(-scale_dpi(13, dpi), 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE,
                                     DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                                     CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");
        st->font_ui    = CreateFontW(-scale_dpi(13, dpi), 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE,
                                     DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                                     CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");

        st->bg_brush   = CreateSolidBrush(RGB(9, 14, 26));
        st->edit_brush = CreateSolidBrush(RGB(17, 27, 48));

        std::wstring initial_dir = st->detected.path.wstring();
        st->edit_path = CreateWindowExW(
            WS_EX_CLIENTEDGE, L"EDIT", initial_dir.c_str(),
            WS_CHILD | WS_VISIBLE | ES_AUTOHSCROLL,
            scale_dpi(28, dpi), scale_dpi(136, dpi), scale_dpi(420, dpi), scale_dpi(30, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_PATH_EDIT), cs->hInstance, nullptr);
        SendMessageW(st->edit_path, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_ui), TRUE);

        st->btn_browse = CreateWindowExW(
            0, L"BUTTON", L"Browse...",
            WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
            scale_dpi(458, dpi), scale_dpi(135, dpi), scale_dpi(94, dpi), scale_dpi(32, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_BROWSE_BTN), cs->hInstance, nullptr);
        SendMessageW(st->btn_browse, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_ui), TRUE);

        // Unlabeled native checkbox + custom STATIC label painted bright on dark navy via WM_CTLCOLORSTATIC
        st->chk_shortcut = CreateWindowExW(
            0, L"BUTTON", L"",
            WS_CHILD | WS_VISIBLE | BS_AUTOCHECKBOX,
            scale_dpi(28, dpi), scale_dpi(178, dpi), scale_dpi(18, dpi), scale_dpi(22, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_SHORTCUT_CHK), cs->hInstance, nullptr);
        SendMessageW(st->chk_shortcut, BM_SETCHECK, BST_CHECKED, 0);

        st->lbl_shortcut = CreateWindowExW(
            0, L"STATIC", L"Create / update Desktop shortcut (KotOR Unscripted)",
            WS_CHILD | WS_VISIBLE | SS_LEFT | SS_NOTIFY | SS_NOPREFIX,
            scale_dpi(52, dpi), scale_dpi(180, dpi), scale_dpi(460, dpi), scale_dpi(22, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_SHORTCUT_LBL), cs->hInstance, nullptr);
        SendMessageW(st->lbl_shortcut, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_ui), TRUE);

        st->progress = CreateWindowExW(
            0, PROGRESS_CLASSW, nullptr,
            WS_CHILD | WS_VISIBLE | PBS_SMOOTH,
            scale_dpi(28, dpi), scale_dpi(218, dpi), scale_dpi(524, dpi), scale_dpi(20, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_PROGRESS_BAR), cs->hInstance, nullptr);
        SendMessageW(st->progress, PBM_SETRANGE32, 0, 1000);

        st->btn_install = CreateWindowExW(
            0, L"BUTTON", L"Install && Launch KotOR: Unscripted",
            WS_CHILD | WS_VISIBLE | BS_DEFPUSHBUTTON,
            scale_dpi(242, dpi), scale_dpi(282, dpi), scale_dpi(310, dpi), scale_dpi(38, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_INSTALL_BTN), cs->hInstance, nullptr);
        SendMessageW(st->btn_install, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_sub), TRUE);

        refresh_mode_for_current_path(st);
        return 0;
    }

    case WM_CTLCOLORSTATIC: {
        HDC hdc = reinterpret_cast<HDC>(wParam);
        HWND ctrl = reinterpret_cast<HWND>(lParam);
        if (st && (ctrl == st->chk_shortcut || ctrl == st->lbl_shortcut)) {
            SetTextColor(hdc, RGB(224, 234, 248));
            SetBkColor(hdc, RGB(9, 14, 26));
            return reinterpret_cast<LRESULT>(st->bg_brush);
        }
        SetTextColor(hdc, RGB(224, 234, 248));
        SetBkColor(hdc, RGB(9, 14, 26));
        return reinterpret_cast<LRESULT>(st->bg_brush);
    }

    case WM_CTLCOLOREDIT: {
        HDC hdc = reinterpret_cast<HDC>(wParam);
        SetTextColor(hdc, RGB(240, 246, 255));
        SetBkColor(hdc, RGB(17, 27, 48));
        return reinterpret_cast<LRESULT>(st->edit_brush);
    }

    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC hdc = BeginPaint(hwnd, &ps);
        paint_setup_client(hwnd, hdc, st);
        EndPaint(hwnd, &ps);
        return 0;
    }

    case WM_PRINTCLIENT: {
        paint_setup_client(hwnd, reinterpret_cast<HDC>(wParam), st);
        return 0;
    }

    case WM_COMMAND: {
        int id = LOWORD(wParam);
        int code = HIWORD(wParam);
        if (id == IDC_PATH_EDIT && code == EN_CHANGE && st && !st->unpacking) {
            refresh_mode_for_current_path(st);
            return 0;
        }
        if (id == IDC_SHORTCUT_LBL && code == STN_CLICKED && st && !st->unpacking) {
            LRESULT cur = SendMessageW(st->chk_shortcut, BM_GETCHECK, 0, 0);
            SendMessageW(st->chk_shortcut, BM_SETCHECK, (cur == BST_CHECKED) ? BST_UNCHECKED : BST_CHECKED, 0);
            return 0;
        }
        if (id == IDC_BROWSE_BTN && !st->unpacking) {
            wchar_t buf[2048]{};
            GetWindowTextW(st->edit_path, buf, 2048);
            std::wstring picked = pick_folder_com(hwnd, buf);
            if (!picked.empty()) {
                fs::path p(picked);
                if (!is_valid_install_dir(p) && _wcsicmp(p.filename().c_str(), L"KotOR Unscripted") != 0) {
                    p /= L"KotOR Unscripted";
                }
                SetWindowTextW(st->edit_path, p.c_str());
                refresh_mode_for_current_path(st);
            }
            return 0;
        }
        if (id == IDC_INSTALL_BTN && !st->unpacking) {
            wchar_t buf[2048]{};
            GetWindowTextW(st->edit_path, buf, 2048);
            std::wstring raw(buf);
            if (raw.empty()) {
                MessageBoxW(hwnd, L"Please choose a destination folder first.", L"KotOR: Unscripted", MB_ICONWARNING);
                return 0;
            }
            st->chosen_dest = fs::path(raw);
            st->make_shortcut = (SendMessageW(st->chk_shortcut, BM_GETCHECK, 0, 0) == BST_CHECKED);
            if (!stop_processes_in_dir(st->chosen_dest, hwnd, true)) {
                return 0;
            }
            st->unpacking = true;
            EnableWindow(st->edit_path, FALSE);
            EnableWindow(st->btn_browse, FALSE);
            EnableWindow(st->chk_shortcut, FALSE);
            EnableWindow(st->lbl_shortcut, FALSE);
            EnableWindow(st->btn_install, FALSE);

            std::thread([st]() {
                try {
                    unscripted_zip::extract_zip_region(
                        st->exe_path,
                        st->trailer.zip_offset,
                        st->trailer.zip_size,
                        st->chosen_dest,
                        true,
                        [st](size_t cur, size_t tot, const std::string& rel) {
                            int permille = static_cast<int>((cur * 1000) / (tot ? tot : 1));
                            {
                                std::lock_guard<std::mutex> lk(st->mu);
                                st->status_line = L"Unpacking (" + std::to_wstring(cur) + L"/" + std::to_wstring(tot)
                                                  + L"): " + utf8_to_wide(rel);
                            }
                            PostMessageW(st->hwnd, WM_UNPACK_PROGRESS, static_cast<WPARAM>(permille), 0);
                        }
                    );
                    write_stripped_launcher_if_needed(st->exe_path, st->trailer.zip_offset, st->chosen_dest);
                    PostMessageW(st->hwnd, WM_UNPACK_FINISHED, 1, 0);
                } catch (const std::exception& ex) {
                    {
                        std::lock_guard<std::mutex> lk(st->mu);
                        st->unpack_error = utf8_to_wide(ex.what());
                    }
                    PostMessageW(st->hwnd, WM_UNPACK_FINISHED, 0, 0);
                }
            }).detach();
            return 0;
        }
        break;
    }

    case WM_UNPACK_PROGRESS: {
        SendMessageW(st->progress, PBM_SETPOS, wParam, 0);
        UINT dpi = GetDpiForWindow(hwnd);
        RECT rc;
        GetClientRect(hwnd, &rc);
        RECT r_stat{scale_dpi(24, dpi), scale_dpi(242, dpi), rc.right - scale_dpi(24, dpi), scale_dpi(280, dpi)};
        InvalidateRect(hwnd, &r_stat, FALSE);
        return 0;
    }

    case WM_UNPACK_FINISHED: {
        st->unpacking = false;
        if (wParam == 1) {
            SendMessageW(st->progress, PBM_SETPOS, 1000, 0);
            write_saved_install_dir(st->opts.reg_subkey, st->chosen_dest);
            if (st->make_shortcut) {
                create_desktop_lnk(st->chosen_dest / L"KotOR Unscripted.exe", st->chosen_dest, st->opts.lnk_override);
            }
            std::wstring launch_err;
            if (!launch_installed_deck(st->chosen_dest, launch_err)) {
                MessageBoxW(hwnd, launch_err.c_str(), L"KotOR: Unscripted", MB_ICONERROR);
            }
            DestroyWindow(hwnd);
        } else {
            EnableWindow(st->edit_path, TRUE);
            EnableWindow(st->btn_browse, TRUE);
            EnableWindow(st->chk_shortcut, TRUE);
            EnableWindow(st->lbl_shortcut, TRUE);
            EnableWindow(st->btn_install, TRUE);
            std::wstring err;
            {
                std::lock_guard<std::mutex> lk(st->mu);
                err = st->unpack_error;
                st->status_line = L"Unpack failed: " + err;
            }
            InvalidateRect(hwnd, nullptr, TRUE);
            MessageBoxW(hwnd, err.c_str(), L"KotOR: Unscripted Setup Error", MB_ICONERROR);
        }
        return 0;
    }

    case WM_CLOSE:
        if (st && st->unpacking) return 0; // Do not abort mid-file write
        DestroyWindow(hwnd);
        return 0;

    case WM_DESTROY:
        if (st) {
            if (st->font_title) DeleteObject(st->font_title);
            if (st->font_sub)   DeleteObject(st->font_sub);
            if (st->font_ui)    DeleteObject(st->font_ui);
            if (st->bg_brush)   DeleteObject(st->bg_brush);
            if (st->edit_brush) DeleteObject(st->edit_brush);
        }
        PostQuitMessage(0);
        return 0;
    }

    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

int run_setup_gui(HINSTANCE hInstance, const fs::path& exe_path, const unscripted_zip::TrailerInfo& trailer, const CliOptions& opts) {
    INITCOMMONCONTROLSEX icc{sizeof(icc), ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&icc);

    SetupUiState state;
    state.exe_path = exe_path;
    state.trailer = trailer;
    state.opts = opts;
    state.detected = detect_install_dir(exe_path, opts);

    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = SetupWndProc;
    wc.hInstance = hInstance;
    wc.hIcon = LoadIconW(hInstance, MAKEINTRESOURCEW(101));
    wc.hIconSm = wc.hIcon;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.lpszClassName = L"KotORUnscriptedSetupWnd";
    RegisterClassExW(&wc);

    UINT dpi = GetDpiForSystem();
    int w = scale_dpi(596, dpi);
    int h = scale_dpi(376, dpi);
    int x = (GetSystemMetrics(SM_CXSCREEN) - w) / 2;
    int y = (GetSystemMetrics(SM_CYSCREEN) - h) / 2;

    HWND hwnd = CreateWindowExW(
        0, wc.lpszClassName, L"KotOR: Unscripted — Standalone Setup",
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
        x, y, w, h, nullptr, nullptr, hInstance, &state);
    ShowWindow(hwnd, opts.preview_bmp_out.empty() ? SW_SHOW : SW_SHOWNOACTIVATE);
    UpdateWindow(hwnd);

    if (!opts.preview_bmp_out.empty()) {
        MSG pump;
        while (PeekMessageW(&pump, nullptr, 0, 0, PM_REMOVE)) {
            TranslateMessage(&pump);
            DispatchMessageW(&pump);
        }
        bool saved = save_hwnd_to_bmp24(hwnd, opts.preview_bmp_out);
        DestroyWindow(hwnd);
        return saved ? 0 : 3;
    }

    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return 0;
}

} // namespace

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE, PWSTR, int) {
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);

    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    CliOptions opts;
    if (argv) {
        for (int i = 1; i < argc; ++i) {
            std::wstring arg(argv[i]);
            if (arg == L"--unpack-to" && i + 1 < argc) {
                opts.unpack_target = fs::path(argv[++i]);
            } else if (arg == L"--no-launch") {
                opts.no_launch = true;
            } else if (arg == L"--save-install-dir") {
                opts.save_install_dir = true;
            } else if (arg == L"--no-drive-scan") {
                opts.no_drive_scan = true;
            } else if (arg == L"--stop-running") {
                opts.stop_running = true;
            } else if (arg == L"--reg-subkey" && i + 1 < argc) {
                opts.reg_subkey = argv[++i];
            } else if (arg == L"--lnk-path" && i + 1 < argc) {
                opts.lnk_override = fs::path(argv[++i]);
            } else if (arg == L"--detect-to" && i + 1 < argc) {
                opts.detect_out = fs::path(argv[++i]);
            } else if (arg == L"--preview-bmp" && i + 1 < argc) {
                opts.preview_bmp_out = fs::path(argv[++i]);
            } else if (arg == L"--delay-ms" && i + 1 < argc) {
                int raw = _wtoi(argv[++i]);
                opts.delay_ms = (std::max)(0, (std::min)(raw, 15000));
            }
        }
        LocalFree(argv);
    }

    fs::path self = self_exe_path();

    // Test / diagnostic helper: report detected install path and source without opening GUI
    if (!opts.detect_out.empty()) {
        InstallDetection det = detect_install_dir(self, opts);
        std::error_code ec;
        if (!opts.detect_out.parent_path().empty()) {
            fs::create_directories(opts.detect_out.parent_path(), ec);
        }
        std::ofstream out(opts.detect_out, std::ios::binary | std::ios::trunc);
        if (!out) {
            CoUninitialize();
            return 2;
        }
        out << (det.existing ? "1" : "0") << "\n"
            << wide_to_utf8(det.source) << "\n"
            << wide_to_utf8(det.path.wstring()) << "\n";
        CoUninitialize();
        return 0;
    }

    auto trailer = unscripted_zip::inspect_self_trailer(self);

    // Headless self-extraction path for automated testing / scripted deployment
    if (!opts.unpack_target.empty()) {
        if (!trailer.has_payload) {
            CoUninitialize();
            return 2;
        }
        try {
            if (opts.delay_ms > 0) {
                Sleep(static_cast<DWORD>(opts.delay_ms));
            }
            if (opts.stop_running) {
                stop_processes_in_dir(opts.unpack_target, nullptr, false);
            }
            unscripted_zip::extract_zip_region(self, trailer.zip_offset, trailer.zip_size, opts.unpack_target, true, nullptr);
            write_stripped_launcher_if_needed(self, trailer.zip_offset, opts.unpack_target);
            if (opts.save_install_dir) {
                write_saved_install_dir(opts.reg_subkey, opts.unpack_target);
            }
            if (!opts.no_launch) {
                std::wstring err;
                launch_installed_deck(opts.unpack_target, err);
            }
            CoUninitialize();
            return 0;
        } catch (...) {
            CoUninitialize();
            return 1;
        }
    }

    // Mode 1: Single-file Self-Unpacking Installer (`KotOR-Unscripted-Setup-<ver>.exe`)
    if (trailer.has_payload) {
        int rc = run_setup_gui(hInstance, self, trailer, opts);
        CoUninitialize();
        return rc;
    }

    // Mode 2: Installed Daily Launcher (`KotOR Unscripted.exe`)
    fs::path install_root = self.parent_path();
    write_saved_install_dir(opts.reg_subkey, install_root);
    cleanup_stale_background_launcher(install_root);
    std::wstring err;
    if (!launch_installed_deck(install_root, err)) {
        MessageBoxW(nullptr, err.c_str(), L"KotOR: Unscripted", MB_ICONERROR);
        CoUninitialize();
        return 1;
    }

    CoUninitialize();
    return 0;
}
