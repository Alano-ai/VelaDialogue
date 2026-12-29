//! Non-activating status and optional captions. Never put speech in window titles.
use crate::{live::Link, window::wide, Result};
use std::{
    mem::{size_of, zeroed},
    ptr::{null, null_mut},
};
use windows_sys::{
    core::w,
    Win32::{
        Foundation::*,
        Graphics::Gdi::*,
        System::LibraryLoader::GetModuleHandleW,
        UI::{HiDpi::GetDpiForWindow, WindowsAndMessaging::*},
    },
};

const FORMAT: u32 = DT_CENTER | DT_WORDBREAK | DT_NOPREFIX | DT_END_ELLIPSIS | DT_EDITCONTROL;

unsafe fn font(dpi: i32) -> HFONT {
    CreateFontW(
        -15 * dpi / 96,
        0,
        0,
        0,
        450,
        0,
        0,
        0,
        DEFAULT_CHARSET as u32,
        0,
        0,
        ANTIALIASED_QUALITY as u32,
        0,
        w!("Microsoft YaHei UI"),
    )
}

unsafe extern "system" fn paint(hwnd: HWND, msg: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    if msg == WM_ERASEBKGND {
        return 1;
    }
    if msg != WM_PAINT {
        return DefWindowProcW(hwnd, msg, w, l);
    }
    let mut ps = zeroed();
    let dc = BeginPaint(hwnd, &mut ps);
    let data = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *const u16;
    if !data.is_null() {
        let mut rect = zeroed();
        GetClientRect(hwnd, &mut rect);
        let canvas = CreateCompatibleDC(dc);
        let image = CreateCompatibleBitmap(dc, rect.right, rect.bottom);
        let old = SelectObject(canvas, image);
        let background = CreateSolidBrush(0x251b12);
        FillRect(canvas, &rect, background);
        DeleteObject(background);
        let dpi = GetDpiForWindow(hwnd).max(96) as i32;
        let f = font(dpi);
        let old_font = SelectObject(canvas, f);
        SetTextColor(canvas, 0xfff8e9);
        SetBkMode(canvas, TRANSPARENT as i32);
        let mut text = rect;
        InflateRect(&mut text, -14 * dpi / 96, -10 * dpi / 96);
        DrawTextW(canvas, data, -1, &mut text, FORMAT);
        BitBlt(dc, 0, 0, rect.right, rect.bottom, canvas, 0, 0, SRCCOPY);
        SelectObject(canvas, old_font);
        SelectObject(canvas, old);
        DeleteObject(image);
        DeleteObject(f);
        DeleteDC(canvas);
    }
    EndPaint(hwnd, &ps);
    0
}

pub fn content(link: &Link, key_failed: bool, fps: u32) -> String {
    let v = &link.panel;
    let mut lines = Vec::new();
    if key_failed {
        lines.push("快捷键已被占用，可用右键菜单操作".to_owned());
    }
    if let Some(s) = v["status"].as_str().filter(|s| !s.is_empty()) {
        lines.push(s.chars().take(100).collect());
    }
    if link.config.captions && link.state.mic {
        if let Some(s) = v["caption"].as_str().filter(|s| !s.is_empty()) {
            lines.push(s.chars().take(130).collect());
        }
    }
    if link.config.metrics {
        let mut perf = vec![format!("{fps} FPS")];
        if let Some(s) = v["backend"].as_str().filter(|s| !s.is_empty()) {
            perf.push(s.into());
        }
        let m = &v["metrics"];
        for (key, label) in [
            ("asr", "识别"),
            ("first_token", "首字"),
            ("tts", "合成"),
            ("tail_to_play", "首声"),
        ] {
            if let Some(t) = m[key].as_u64() {
                perf.push(format!("{label} {t} ms"));
            }
        }
        if let Some(t) = m["token_rate"].as_f64() {
            perf.push(format!("{t:.1} tok/s"));
        } else if let Some(t) = m["chars_s"].as_f64() {
            perf.push(format!("{t:.1} 字/s"));
        }
        if let Some(t) = m["vram_mb"].as_u64() {
            perf.push(format!("整卡 {:.1} GiB", t as f32 / 1024.));
        }
        if let Some(t) = m["rtf"].as_f64() {
            perf.push(format!("合成 RTF {t:.2}"));
        }
        if let Some(count) = m["drafts"].as_u64().filter(|n| *n > 0) {
            let hit = if m["anticipated"] == true {
                "，提前命中"
            } else {
                ""
            };
            perf.push(format!("草稿 {count} 次{hit}"));
        }
        for row in perf.chunks(4) {
            lines.push(row.join("   ·   "));
        }
    }
    lines.join("\n")
}

pub struct Panel {
    hwnd: HWND,
    text: Vec<u16>,
    previous: (i32, i32, i32, i32, bool),
}

impl Panel {
    pub unsafe fn new(parent: HWND) -> Result<Self> {
        let class = WNDCLASSW {
            lpfnWndProc: Some(paint),
            hInstance: GetModuleHandleW(null()),
            lpszClassName: w!("VelaDialogueCaption"),
            ..zeroed()
        };
        RegisterClassW(&class);
        let hwnd = CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            class.lpszClassName,
            w!("VelaDialogue"),
            WS_POPUP,
            0,
            0,
            0,
            0,
            parent,
            null_mut(),
            class.hInstance,
            null(),
        );
        if hwnd.is_null() {
            return Err(std::io::Error::last_os_error().into());
        }
        SetLayeredWindowAttributes(hwnd, 0, 241, LWA_ALPHA);
        Ok(Self {
            hwnd,
            text: Vec::new(),
            previous: (0, 0, 0, 0, false),
        })
    }

    pub unsafe fn update(&mut self, parent: HWND, value: &str, top: bool) {
        if value.is_empty() {
            if !self.text.is_empty() {
                ShowWindow(self.hwnd, SW_HIDE);
                SetWindowLongPtrW(self.hwnd, GWLP_USERDATA, 0);
                self.text.clear();
            }
            return;
        }
        let dpi = GetDpiForWindow(parent).max(96) as i32;
        let mut r = zeroed();
        GetWindowRect(parent, &mut r);
        let state = (r.left, r.top, r.right, dpi, top);
        let text = wide(value);
        if self.text == text && self.previous == state {
            return;
        }
        self.previous = state;
        self.text = text;
        SetWindowLongPtrW(self.hwnd, GWLP_USERDATA, self.text.as_ptr() as isize);
        let mut monitor = MONITORINFO {
            cbSize: size_of::<MONITORINFO>() as u32,
            ..zeroed()
        };
        GetMonitorInfoW(
            MonitorFromWindow(parent, MONITOR_DEFAULTTONEAREST),
            &mut monitor,
        );
        let work = monitor.rcWork;
        let width = if value.chars().count() > 26 { 476 } else { 286 } * dpi / 96;
        let width = width.min((work.right - work.left - 16).max(200));
        let mut measure = RECT {
            right: width - 28 * dpi / 96,
            ..zeroed()
        };
        let dc = GetDC(self.hwnd);
        let f = font(dpi);
        let previous = SelectObject(dc, f);
        DrawTextW(
            dc,
            self.text.as_ptr(),
            -1,
            &mut measure,
            FORMAT | DT_CALCRECT,
        );
        SelectObject(dc, previous);
        DeleteObject(f);
        ReleaseDC(self.hwnd, dc);
        let height = (measure.bottom + 22 * dpi / 96).clamp(42 * dpi / 96, 194 * dpi / 96);
        let x =
            ((r.right + r.left - width) / 2).clamp(work.left, (work.right - width).max(work.left));
        let pad = (r.bottom - r.top) / 13;
        let mut y = r.bottom - pad;
        if y + height > work.bottom {
            y = r.top + pad - height;
        }
        y = y.clamp(work.top, (work.bottom - height).max(work.top));
        let curve = 26 * dpi / 96;
        let region = CreateRoundRectRgn(0, 0, width + 1, height + 1, curve, curve);
        if SetWindowRgn(self.hwnd, region, 0) == 0 {
            DeleteObject(region);
        }
        SetWindowPos(
            self.hwnd,
            if top { HWND_TOPMOST } else { HWND_NOTOPMOST },
            x,
            y,
            width,
            height,
            SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
        );
        RedrawWindow(
            self.hwnd,
            null(),
            null_mut(),
            RDW_INVALIDATE | RDW_UPDATENOW,
        );
    }
}

impl Drop for Panel {
    fn drop(&mut self) {
        unsafe {
            SetWindowLongPtrW(self.hwnd, GWLP_USERDATA, 0);
            DestroyWindow(self.hwnd);
        }
    }
}
