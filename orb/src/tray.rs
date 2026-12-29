use crate::{
    live::{Link, State},
    window::wide,
};
use std::{
    io,
    mem::{size_of, zeroed},
    ptr::{null, null_mut},
};
use windows_sys::{
    core::w,
    Win32::{
        Foundation::*,
        UI::{
            Input::KeyboardAndMouse::{
                RegisterHotKey, UnregisterHotKey, MOD_ALT, MOD_CONTROL, MOD_NOREPEAT,
            },
            Shell::*,
            WindowsAndMessaging::*,
        },
    },
};

pub const TRAY_SIGNAL: u32 = WM_APP + 131;
pub const MENU_EVENT: u32 = WM_APP + 132;
pub const KEY_ID: i32 = 201;

pub fn taskbar_created() -> u32 {
    static MESSAGE: std::sync::OnceLock<u32> = std::sync::OnceLock::new();
    *MESSAGE.get_or_init(|| unsafe { RegisterWindowMessageW(w!("TaskbarCreated")) })
}

pub struct Tray {
    data: NOTIFYICONDATAW,
    pub added: bool,
    pub key: bool,
}

impl Tray {
    pub unsafe fn new(hwnd: HWND) -> Self {
        let mut data: NOTIFYICONDATAW = zeroed();
        data.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
        data.hWnd = hwnd;
        data.uID = 1;
        data.uCallbackMessage = TRAY_SIGNAL;
        data.uFlags = NIF_TIP | NIF_MESSAGE | NIF_ICON;
        let mut pixels = [0u8; 32 * 32 * 4];
        let mut mask = [255u8; 128];
        for y in 0..32 {
            for x in 0..32 {
                let a = (x as f32 - 15.5) / 15.;
                let b = (y as f32 - 15.5) / 15.;
                if a.hypot(b) > 1. {
                    continue;
                }
                let glow = (1. - ((b - 0.34 * (a * 3.).sin()) * 2.).abs()).max(0.);
                let i = 4 * (x + y * 32);
                pixels[i..i + 4].copy_from_slice(&[
                    244,
                    (88. - 48. * b + glow * 114.) as u8,
                    (83. + 60. * a + glow * 70.) as u8,
                    255,
                ]);
                mask[4 * y + x / 8] &= !(128 >> (x % 8));
            }
        }
        data.hIcon = CreateIcon(null_mut(), 32, 32, 1, 32, mask.as_ptr(), pixels.as_ptr());
        let mut tray = Self {
            data,
            added: false,
            key: false,
        };
        tray.tooltip("VelaDialogue · 正在启动");
        tray
    }

    pub unsafe fn tooltip(&mut self, s: &str) {
        self.data.szTip.fill(0);
        for (x, c) in self.data.szTip[..127].iter_mut().zip(s.encode_utf16()) {
            *x = c;
        }
        self.added =
            Shell_NotifyIconW(if self.added { NIM_MODIFY } else { NIM_ADD }, &self.data) != 0;
    }

    pub unsafe fn hotkey(&mut self, enabled: bool) -> bool {
        if enabled != self.key {
            self.key = if enabled {
                RegisterHotKey(
                    self.data.hWnd,
                    KEY_ID,
                    MOD_CONTROL | MOD_ALT | MOD_NOREPEAT,
                    b'V' as u32,
                ) != 0
            } else {
                UnregisterHotKey(self.data.hWnd, KEY_ID);
                false
            };
        }
        !enabled || self.key
    }

    pub unsafe fn show(&self) {
        let hwnd = self.data.hWnd;
        ShowWindow(hwnd, SW_RESTORE);
        SetForegroundWindow(hwnd);
    }

    // Menu labels and actions use the last *confirmed* device state.
    pub unsafe fn menu(&self, state: State, pt: POINT) -> io::Result<bool> {
        let hwnd = self.data.hWnd;
        let menu = CreatePopupMenu();
        if menu.is_null() {
            return Ok(false);
        }
        let action = state.click();
        let name = match action {
            Some("hangup") => "挂断通话",
            Some("start") => "接通语音",
            _ => "暂时不可接通",
        };
        let disabled = if action.is_some() { 0 } else { MF_GRAYED };
        let add = |id: usize, title: &str, flags: u32| {
            AppendMenuW(menu, MF_STRING | flags, id, wide(title).as_ptr());
        };
        add(
            1,
            &format!("{name}{}", if self.key { "\tCtrl+Alt+V" } else { "" }),
            disabled,
        );
        add(2, "打断回复\tEsc", if state.mic { 0 } else { MF_GRAYED });
        add(3, "显示语音球", 0);
        add(4, "移回屏幕中央", 0);
        AppendMenuW(menu, MF_SEPARATOR, 0, null());
        add(5, "设置与模型…", 0);
        add(6, "音频设备…", 0);
        add(7, "会话历史…", 0);
        add(8, "语音球外观…", 0);
        AppendMenuW(menu, MF_SEPARATOR, 0, null());
        add(9, "退出 VelaDialogue", 0);
        SetForegroundWindow(hwnd);
        let cmd = TrackPopupMenu(
            menu,
            TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
            pt.x,
            pt.y,
            0,
            hwnd,
            null(),
        );
        DestroyMenu(menu);
        PostMessageW(hwnd, WM_NULL, 0, 0);
        match cmd {
            1 => {
                if let Some(name) = action {
                    Link::send(name)?;
                }
            }
            2 => Link::send("interrupt")?,
            3 => self.show(),
            4 => {
                let mut rect = zeroed();
                GetWindowRect(hwnd, &mut rect);
                let x = (GetSystemMetrics(SM_CXSCREEN) - (rect.right - rect.left)) / 2;
                let y = (GetSystemMetrics(SM_CYSCREEN) - (rect.bottom - rect.top)) / 2;
                SetWindowPos(
                    hwnd,
                    null_mut(),
                    x,
                    y,
                    0,
                    0,
                    SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER,
                );
                Link::send(&format!("move {x} {y}"))?;
                self.show();
            }
            5 => Link::send("settings models")?,
            6 => Link::send("settings audio")?,
            7 => Link::send("settings history")?,
            8 => Link::send("settings appearance")?,
            9 => return Ok(true),
            _ => {}
        }
        Ok(false)
    }
}

impl Drop for Tray {
    fn drop(&mut self) {
        unsafe {
            self.hotkey(false);
            Shell_NotifyIconW(NIM_DELETE, &self.data);
            if !self.data.hIcon.is_null() {
                DestroyIcon(self.data.hIcon);
            }
        }
    }
}
