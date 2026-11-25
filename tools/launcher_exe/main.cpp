// KotOR: Unscripted — Native Win32 C++17 Self-Unpacking Setup & Daily Launcher
// Copyright (C) 2026 KennyG1990 — Licensed under GPL-3.0-or-later.
//
// Operates in two modes from a single zero-DLL, zero-UAC executable:
//   1. Self-Unpacking Installer Mode (`KotOR-Unscripted-Setup-<ver>.exe`):
//      Detects the appended `[zip_offset][zip_size]["KOTORUNS"]` trailer, shows a sleek Old Republic dark-mode
//      Win32 destination picker (defaulting to `%LOCALAPPDATA%\Programs\KotOR Unscripted`), extracts and CRC-32
//      verifies every file, optionally creates a Desktop shortcut (`IShellLinkW`), and launches the installed deck.
//      Also supports `--unpack-to "<folder>" [--no-launch]` for automated end-to-end verification.
//   2. Installed Daily Launcher Mode (`KotOR Unscripted.exe` inside the unpacked folder):
//      Spawns bundled `python\python.exe tools\launcher.py` cleanly with `CREATE_NO_WINDOW` to open the 16-slide
//      Convention Hype Deck, KotOR I/II profile selector, and 5-point live AI/file verifier.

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
#include <dwmapi.h>
#include <objbase.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>

#include <atomic>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "inflate_zip.hpp"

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

std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    std::wstring out(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), n);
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

bool create_desktop_lnk(const fs::path& target_exe, const fs::path& work_dir) {
    PWSTR desktop_raw = nullptr;
    if (FAILED(SHGetKnownFolderPath(FOLDERID_Desktop, 0, nullptr, &desktop_raw)) || !desktop_raw) {
        return false;
    }
    fs::path lnk_path = fs::path(desktop_raw) / L"KotOR Unscripted.lnk";
    CoTaskMemFree(desktop_raw);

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

// GUI State for Self-Unpacking Setup Window
struct SetupUiState {
    fs::path exe_path;
    unscripted_zip::TrailerInfo trailer;
    HWND hwnd = nullptr;
    HWND edit_path = nullptr;
    HWND btn_browse = nullptr;
    HWND chk_shortcut = nullptr;
    HWND btn_install = nullptr;
    HWND progress = nullptr;
    HFONT font_title = nullptr;
    HFONT font_sub = nullptr;
    HFONT font_ui = nullptr;
    HBRUSH bg_brush = nullptr;
    HBRUSH edit_brush = nullptr;

    std::mutex mu;
    std::wstring status_line = L"Ready to unpack standalone mod engine, Python 3.12 runtime & 16-slide launcher.";
    bool unpacking = false;
    std::wstring unpack_error;
    fs::path chosen_dest;
    bool make_shortcut = true;
};

int scale_dpi(int px, UINT dpi) {
    return MulDiv(px, static_cast<int>(dpi), 96);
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

        std::wstring def_dir = default_install_dir().wstring();
        st->edit_path = CreateWindowExW(
            WS_EX_CLIENTEDGE, L"EDIT", def_dir.c_str(),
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

        st->chk_shortcut = CreateWindowExW(
            0, L"BUTTON", L"Create Desktop shortcut (KotOR Unscripted)",
            WS_CHILD | WS_VISIBLE | BS_AUTOCHECKBOX,
            scale_dpi(28, dpi), scale_dpi(178, dpi), scale_dpi(360, dpi), scale_dpi(24, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_SHORTCUT_CHK), cs->hInstance, nullptr);
        SendMessageW(st->chk_shortcut, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_ui), TRUE);
        SendMessageW(st->chk_shortcut, BM_SETCHECK, BST_CHECKED, 0);

        st->progress = CreateWindowExW(
            0, PROGRESS_CLASSW, nullptr,
            WS_CHILD | WS_VISIBLE | PBS_SMOOTH,
            scale_dpi(28, dpi), scale_dpi(218, dpi), scale_dpi(524, dpi), scale_dpi(20, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_PROGRESS_BAR), cs->hInstance, nullptr);
        SendMessageW(st->progress, PBM_SETRANGE32, 0, 1000);

        st->btn_install = CreateWindowExW(
            0, L"BUTTON", L"Unpack & Open KotOR: Unscripted Setup  >",
            WS_CHILD | WS_VISIBLE | BS_DEFPUSHBUTTON,
            scale_dpi(292, dpi), scale_dpi(282, dpi), scale_dpi(260, dpi), scale_dpi(38, dpi),
            hwnd, reinterpret_cast<HMENU>(IDC_INSTALL_BTN), cs->hInstance, nullptr);
        SendMessageW(st->btn_install, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_sub), TRUE);
        return 0;
    }

    case WM_CTLCOLORSTATIC: {
        HDC hdc = reinterpret_cast<HDC>(wParam);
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
        DrawTextW(hdc, L"OLD REPUBLIC STANDALONE MOD INSTALLER • ZERO ADMIN REQUIRED", -1, &r_kicker, DT_LEFT | DT_SINGLELINE);

        SelectObject(hdc, st->font_title);
        SetTextColor(hdc, RGB(235, 184, 86));
        RECT r_title{scale_dpi(28, dpi), scale_dpi(40, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(74, dpi)};
        DrawTextW(hdc, L"KOTOR: UNSCRIPTED — SETUP", -1, &r_title, DT_LEFT | DT_SINGLELINE);

        SelectObject(hdc, st->font_ui);
        SetTextColor(hdc, RGB(166, 184, 212));
        RECT r_desc{scale_dpi(28, dpi), scale_dpi(72, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(110, dpi)};
        DrawTextW(hdc, L"Choose a folder for KotOR: Unscripted. Your Steam or GOG Knights of the Old Republic folder is never modified.", -1, &r_desc, DT_LEFT | DT_WORDBREAK);

        SelectObject(hdc, st->font_sub);
        SetTextColor(hdc, RGB(235, 184, 86));
        RECT r_lbl{scale_dpi(28, dpi), scale_dpi(114, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(134, dpi)};
        DrawTextW(hdc, L"Standalone Destination Folder:", -1, &r_lbl, DT_LEFT | DT_SINGLELINE);

        std::wstring status_copy;
        {
            std::lock_guard<std::mutex> lk(st->mu);
            status_copy = st->status_line;
        }
        SelectObject(hdc, st->font_ui);
        SetTextColor(hdc, RGB(190, 208, 235));
        RECT r_stat{scale_dpi(28, dpi), scale_dpi(246, dpi), rc.right - scale_dpi(28, dpi), scale_dpi(276, dpi)};
        DrawTextW(hdc, status_copy.c_str(), -1, &r_stat, DT_LEFT | DT_SINGLELINE | DT_PATH_ELLIPSIS);

        EndPaint(hwnd, &ps);
        return 0;
    }

    case WM_COMMAND: {
        int id = LOWORD(wParam);
        if (id == IDC_BROWSE_BTN && !st->unpacking) {
            wchar_t buf[2048]{};
            GetWindowTextW(st->edit_path, buf, 2048);
            std::wstring picked = pick_folder_com(hwnd, buf);
            if (!picked.empty()) {
                fs::path p(picked);
                if (p.filename() != L"KotOR Unscripted") {
                    p /= L"KotOR Unscripted";
                }
                SetWindowTextW(st->edit_path, p.c_str());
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
            st->unpacking = true;
            EnableWindow(st->edit_path, FALSE);
            EnableWindow(st->btn_browse, FALSE);
            EnableWindow(st->chk_shortcut, FALSE);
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
            if (st->make_shortcut) {
                create_desktop_lnk(st->chosen_dest / L"KotOR Unscripted.exe", st->chosen_dest);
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

int run_setup_gui(HINSTANCE hInstance, const fs::path& exe_path, const unscripted_zip::TrailerInfo& trailer) {
    INITCOMMONCONTROLSEX icc{sizeof(icc), ICC_PROGRESS_CLASS | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&icc);

    SetupUiState state;
    state.exe_path = exe_path;
    state.trailer = trailer;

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
    ShowWindow(hwnd, SW_SHOW);
    UpdateWindow(hwnd);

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
    fs::path unpack_target;
    bool no_launch = false;
    if (argv) {
        for (int i = 1; i < argc; ++i) {
            std::wstring arg(argv[i]);
            if (arg == L"--unpack-to" && i + 1 < argc) {
                unpack_target = fs::path(argv[++i]);
            } else if (arg == L"--no-launch") {
                no_launch = true;
            }
        }
        LocalFree(argv);
    }

    fs::path self = self_exe_path();
    auto trailer = unscripted_zip::inspect_self_trailer(self);

    // Headless self-extraction path for automated testing / scripted deployment
    if (!unpack_target.empty()) {
        if (!trailer.has_payload) {
            CoUninitialize();
            return 2;
        }
        try {
            unscripted_zip::extract_zip_region(self, trailer.zip_offset, trailer.zip_size, unpack_target, true, nullptr);
            write_stripped_launcher_if_needed(self, trailer.zip_offset, unpack_target);
            if (!no_launch) {
                std::wstring err;
                launch_installed_deck(unpack_target, err);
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
        int rc = run_setup_gui(hInstance, self, trailer);
        CoUninitialize();
        return rc;
    }

    // Mode 2: Installed Daily Launcher (`KotOR Unscripted.exe`)
    std::wstring err;
    if (!launch_installed_deck(self.parent_path(), err)) {
        MessageBoxW(nullptr, err.c_str(), L"KotOR: Unscripted", MB_ICONERROR);
        CoUninitialize();
        return 1;
    }

    CoUninitialize();
    return 0;
}
