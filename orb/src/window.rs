use crate::{
    live::{Config, Link},
    panel::{self, Panel},
    tray::{taskbar_created, Tray, KEY_ID, MENU_EVENT, TRAY_SIGNAL},
    Motion, Renderer, Result, LABELS,
};
use std::{
    io,
    mem::{size_of, zeroed},
    ptr::{null, null_mut},
    time::{Duration, Instant},
};
use windows_sys::{
    core::w,
    Win32::{
        Foundation::*,
        Graphics::Gdi::*,
        System::LibraryLoader::GetModuleHandleW,
        UI::{
            HiDpi::*,
            Input::KeyboardAndMouse::{ReleaseCapture, SetCapture},
            WindowsAndMessaging::*,
        },
    },
};

pub(crate) fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}

pub fn alert(text: &str) {
    unsafe {
        MessageBoxW(
            null_mut(),
            wide(text).as_ptr(),
            w!("VelaDialogue · 语音球错误"),
            MB_ICONERROR,
        );
    }
}

const TASKBAR_EVENT: u32 = WM_APP + 133;

unsafe extern "system" fn proc(hwnd: HWND, msg: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    match msg {
        TRAY_SIGNAL => {
            PostMessageW(hwnd, MENU_EVENT, w, l);
            0
        }
        // Explorer broadcasts with SendMessage. Forward to the message loop,
        // which owns the icon and can safely add it again after a shell restart.
        msg if msg >= 0xc000 && msg == taskbar_created() => {
            PostMessageW(hwnd, TASKBAR_EVENT, w, l);
            0
        }
        WM_CLOSE => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, w, l),
    }
}

// A top-down DIB preserves per-pixel transparency on both Vulkan and D3D12.
struct Layer {
    hwnd: HWND,
    dc: HDC,
    image: HBITMAP,
    previous: HGDIOBJ,
    data: *mut u8,
    size: i32,
}

impl Drop for Layer {
    fn drop(&mut self) {
        unsafe {
            if !self.previous.is_null() {
                SelectObject(self.dc, self.previous);
            }
            if !self.image.is_null() {
                DeleteObject(self.image);
            }
            if !self.dc.is_null() {
                DeleteDC(self.dc);
            }
            if IsWindow(self.hwnd) != 0 {
                DestroyWindow(self.hwnd);
            }
        }
    }
}

impl Layer {
    unsafe fn create(size: i32, live: bool, direct: bool) -> Result<Self> {
        let class = WNDCLASSW {
            lpfnWndProc: Some(proc),
            hInstance: GetModuleHandleW(null()),
            hCursor: LoadCursorW(null_mut(), IDC_HAND),
            lpszClassName: if live {
                w!("VelaDialogueOrbLive")
            } else {
                w!("VelaDialogueOrbPreview")
            },
            ..zeroed()
        };
        if RegisterClassW(&class) == 0 && GetLastError() != ERROR_CLASS_ALREADY_EXISTS {
            return Err(io::Error::last_os_error().into());
        }
        let hwnd = CreateWindowExW(
            (if direct {
                WS_EX_NOREDIRECTIONBITMAP
            } else {
                WS_EX_LAYERED
            }) | WS_EX_TOPMOST,
            class.lpszClassName,
            if live {
                w!("VelaDialogue · 加载 · 麦克风已关")
            } else {
                w!("VelaDialogue · 语音球预览")
            },
            WS_POPUP,
            (GetSystemMetrics(SM_CXSCREEN) - size) / 2,
            (GetSystemMetrics(SM_CYSCREEN) - size) / 2,
            size,
            size,
            null_mut(),
            null_mut(),
            class.hInstance,
            null(),
        );
        if hwnd.is_null() {
            return Err(io::Error::last_os_error().into());
        }
        let mut layer = Self {
            hwnd,
            dc: if direct {
                null_mut()
            } else {
                CreateCompatibleDC(null_mut())
            },
            image: null_mut(),
            previous: null_mut(),
            data: null_mut(),
            size,
        };
        if direct {
            layer.region();
            return Ok(layer);
        }
        if layer.dc.is_null() {
            return Err(io::Error::last_os_error().into());
        }
        layer.bitmap()?;
        Ok(layer)
    }

    unsafe fn region(&self) {
        let r = CreateEllipticRgn(0, 0, self.size, self.size);
        if SetWindowRgn(self.hwnd, r, 0) == 0 {
            DeleteObject(r);
        }
    }

    unsafe fn bitmap(&mut self) -> Result<()> {
        let size = self.size;
        let info = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: size,
                biHeight: -size,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                ..zeroed()
            },
            ..zeroed()
        };
        let mut bits = null_mut();
        let image = CreateDIBSection(self.dc, &info, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
        if image.is_null() || bits.is_null() {
            return Err(io::Error::last_os_error().into());
        }
        let old = SelectObject(self.dc, image);
        if old.is_null() {
            DeleteObject(image);
            return Err(io::Error::last_os_error().into());
        }
        if self.previous.is_null() {
            self.previous = old;
        } else {
            DeleteObject(old);
        }
        self.image = image;
        self.data = bits.cast();
        Ok(())
    }

    unsafe fn adjust(
        &mut self,
        renderer: &mut Renderer,
        dpi: u32,
        config: &Config,
        place: bool,
    ) -> Result<()> {
        let mut rect = zeroed();
        GetWindowRect(self.hwnd, &mut rect);
        let size = extent(dpi, config.size, self.dc.is_null());
        let (mut x, mut y) = (
            (rect.left + rect.right - size) / 2,
            (rect.top + rect.bottom - size) / 2,
        );
        if place {
            if let Some(point) = config.position {
                (x, y) = point;
            }
        }
        let point = POINT {
            x: x + size / 2,
            y: y + size / 2,
        };
        let monitor = MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST);
        let mut info = MONITORINFO {
            cbSize: size_of::<MONITORINFO>() as u32,
            ..zeroed()
        };
        if GetMonitorInfoW(monitor, &mut info) != 0 {
            let work = info.rcWork;
            x = x.clamp(work.left, (work.right - size).max(work.left));
            y = y.clamp(work.top, (work.bottom - size).max(work.top));
        }
        let resized = self.size != size;
        self.size = size;
        SetWindowPos(
            self.hwnd,
            if config.topmost {
                HWND_TOPMOST
            } else {
                HWND_NOTOPMOST
            },
            x,
            y,
            size,
            size,
            SWP_NOACTIVATE,
        );
        if resized {
            renderer.resize(size as u32)?;
            if self.dc.is_null() {
                self.region();
            } else {
                self.bitmap()?;
            }
        }
        Ok(())
    }

    unsafe fn present(&mut self, renderer: &Renderer, motion: &Motion) -> Result<()> {
        if self.dc.is_null() {
            return renderer.present(&motion.frame);
        }
        // The DIB owns this memory until Drop. Only this thread accesses the DC.
        GdiFlush();
        let bytes = std::slice::from_raw_parts_mut(self.data, (self.size * self.size * 4) as usize);
        renderer.draw(&motion.frame, bytes)?;
        let blend = BLENDFUNCTION {
            BlendOp: AC_SRC_OVER as u8,
            BlendFlags: 0,
            SourceConstantAlpha: 255,
            AlphaFormat: AC_SRC_ALPHA as u8,
        };
        let size = SIZE {
            cx: self.size,
            cy: self.size,
        };
        if UpdateLayeredWindow(
            self.hwnd,
            null_mut(),
            null(),
            &size,
            self.dc,
            &POINT { x: 0, y: 0 },
            0,
            &blend,
            ULW_ALPHA,
        ) == 0
        {
            return Err(io::Error::last_os_error().into());
        }
        Ok(())
    }
}

fn extent(dpi: u32, percent: i32, direct: bool) -> i32 {
    let size = (384 * dpi as i32 / 96 * percent / 100).clamp(192, 1152);
    if direct {
        size
    } else {
        ((size + 32) / 64) * 64
    }
}

unsafe fn create(live: bool, dpi: u32) -> Result<(Layer, Renderer)> {
    let backend = std::env::var("VELA_RENDERER").unwrap_or_default();
    if backend != "layered" {
        let size = extent(dpi, 100, true);
        let layer = Layer::create(size, live, true)?;
        let result = std::panic::catch_unwind(|| Renderer::direct(size as u32, layer.hwnd));
        match result {
            Ok(Ok(renderer)) => return Ok((layer, renderer)),
            Ok(Err(e)) => eprintln!("DirectComposition unavailable: {e}"),
            Err(_) => eprintln!("DX12 initialization failed"),
        }
        if backend == "direct" {
            return Err("DirectComposition unavailable".into());
        }
    }
    let size = extent(dpi, 100, false);
    let layer = Layer::create(size, live, false)?;
    let renderer = pollster::block_on(Renderer::new(size as u32))?;
    Ok((layer, renderer))
}

fn cadence(live: bool, mode: usize, idle: u32, energy: f32, quiet: f32, hover: bool) -> u32 {
    if !live || hover || mode == 2 || mode == 3 || (mode == 1 && (energy > 0.06 || quiet < 0.8)) {
        60
    } else if mode == 4 || mode == 1 {
        24
    } else {
        idle
    }
}

pub fn run(live: bool) -> Result<()> {
    unsafe {
        SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        let mut dpi = GetDpiForSystem();
        let (mut layer, mut renderer) = create(live, dpi)?;
        let hwnd = layer.hwnd;
        let mut motion = Motion::new(layer.size as u32);
        let mut mode = if live { 4 } else { 0 };
        motion.animate(1., mode, false, 0.);
        layer.present(&renderer, &motion)?;
        ShowWindow(hwnd, SW_SHOW);
        let mut tray = live.then(|| Tray::new(hwnd));
        let mut panel = if live { Some(Panel::new(hwnd)?) } else { None };
        let mut link = if live { Some(Link::connect()?) } else { None };
        let mut auto = !live;
        let mut titled = None;
        let mut title = String::new();
        let mut last = Instant::now();
        let mut changed = last;
        let mut deadline = last;
        let mut active = last;
        let mut count_at = last;
        let mut count = 0u32;
        let mut fps = 0u32;
        let mut key_error_until = last;
        let mut press: Option<(POINT, RECT, bool)> = None;
        let mut closed = false;
        let mut panel_text = String::new();
        let mut next_panel = last;
        loop {
            if let Some(l) = &mut link {
                if !l.update() {
                    return Ok(());
                }
                let new_dpi = GetDpiForWindow(hwnd).max(96);
                if l.changed || (dpi != new_dpi && press.is_none()) {
                    dpi = new_dpi;
                    layer.adjust(&mut renderer, dpi, &l.config, l.changed)?;
                    motion.frame[0][3] = 2.76 / layer.size as f32;
                    motion.theme = l.config.color;
                    motion.opacity = l.config.opacity;
                    if !tray.as_mut().unwrap().hotkey(l.config.hotkey) {
                        key_error_until = Instant::now() + Duration::from_secs(5);
                    }
                    deadline = Instant::now();
                    next_panel = deadline;
                }
                if mode != l.state.mode {
                    deadline = Instant::now();
                    next_panel = deadline;
                }
                mode = l.state.mode;
            }
            let mut msg: MSG = zeroed();
            while PeekMessageW(&mut msg, null_mut(), 0, 0, PM_REMOVE) != 0 {
                let mut pt: POINT = zeroed();
                GetCursorPos(&mut pt);
                match msg.message {
                    WM_QUIT => return Ok(()),
                    WM_RBUTTONUP if !live => return Ok(()),
                    WM_RBUTTONUP | MENU_EVENT if live => {
                        let tray = tray.as_ref().unwrap();
                        if msg.message == WM_RBUTTONUP
                            || matches!(msg.lParam as u32, WM_RBUTTONUP | WM_CONTEXTMENU)
                        {
                            closed = tray.menu(link.as_ref().unwrap().state, pt)?;
                        } else if msg.lParam as u32 == WM_LBUTTONUP {
                            tray.show();
                        }
                        if closed {
                            return Ok(());
                        }
                    }
                    WM_HOTKEY
                        if live && msg.wParam == KEY_ID as usize && tray.as_ref().unwrap().key =>
                    {
                        click(&link, &mut mode, &mut auto)?;
                    }
                    WM_KEYDOWN if msg.lParam & (1 << 30) == 0 => match msg.wParam {
                        27 if live => Link::send("interrupt")?,
                        27 => return Ok(()),
                        32 => click(&link, &mut mode, &mut auto)?,
                        49..=54 if !live => {
                            mode = msg.wParam - 49;
                            auto = false;
                        }
                        65 if !live => {
                            auto = true;
                            mode = 0;
                            changed = Instant::now();
                        }
                        _ => {}
                    },
                    WM_LBUTTONDOWN => {
                        let mut rect = zeroed();
                        GetWindowRect(hwnd, &mut rect);
                        press = Some((pt, rect, false));
                        SetCapture(hwnd);
                    }
                    WM_MOUSEMOVE => {
                        if let Some((start, rect, moved)) = &mut press {
                            let (dx, dy) = (pt.x - start.x, pt.y - start.y);
                            *moved |= dx.abs() + dy.abs() > 5;
                            if *moved {
                                SetWindowPos(
                                    hwnd,
                                    null_mut(),
                                    rect.left + dx,
                                    rect.top + dy,
                                    0,
                                    0,
                                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                                );
                            }
                        }
                    }
                    WM_LBUTTONUP => {
                        match press.take() {
                            Some((_, _, false)) => click(&link, &mut mode, &mut auto)?,
                            Some((_, _, true)) if live => {
                                let mut rect = zeroed();
                                GetWindowRect(hwnd, &mut rect);
                                Link::send(&format!("move {} {}", rect.left, rect.top))?;
                            }
                            _ => {}
                        }
                        ReleaseCapture();
                    }
                    TASKBAR_EVENT if live => {
                        let t = tray.as_mut().unwrap();
                        t.added = false;
                        t.tooltip(&title);
                    }
                    _ => {
                        TranslateMessage(&msg);
                        DispatchMessageW(&msg);
                    }
                }
            }
            if auto && changed.elapsed() >= Duration::from_secs(3) {
                mode = (mode + 1) % 4;
                changed = Instant::now();
            }
            let mic = link.as_ref().is_some_and(|l| l.state.mic);
            let recovering = link.as_ref().is_some_and(|l| l.state.recovering);
            if titled != Some((mode, auto, mic, recovering)) {
                title = if live {
                    format!(
                        "VelaDialogue · {} · 麦克风已{}",
                        if recovering { "重连" } else { LABELS[mode] },
                        if mic { "开" } else { "关" }
                    )
                } else {
                    format!(
                        "VelaDialogue · {} · {} · 模拟预览",
                        LABELS[mode],
                        if auto { "轮播" } else { "手动" }
                    )
                };
                SetWindowTextW(hwnd, wide(&title).as_ptr());
                if let Some(t) = &mut tray {
                    t.tooltip(&title);
                }
                titled = Some((mode, auto, mic, recovering));
            }
            let now = Instant::now();
            if now < deadline {
                let ms = (deadline - now).as_millis().max(1) as u32;
                MsgWaitForMultipleObjectsEx(0, null(), ms, QS_ALLINPUT, MWMO_INPUTAVAILABLE);
                continue;
            }
            let dt = now.duration_since(last).as_secs_f32().min(0.10);
            last = now;
            let mut pt = zeroed();
            GetCursorPos(&mut pt);
            let hover = WindowFromPoint(pt) == hwnd;
            let idle = link.as_ref().map_or(15, |l| l.config.idle_fps);
            let energy = link.as_ref().map_or(0., |l| l.state.energy);
            if energy > 0.06 {
                active = now;
            }
            let hz = cadence(
                live,
                mode,
                idle,
                energy,
                active.elapsed().as_secs_f32(),
                hover,
            );
            let interval = Duration::from_secs_f64(1. / hz as f64);
            deadline += interval;
            if deadline < now {
                deadline = now + interval;
            }
            if let Some(l) = &link {
                motion.animate(dt, mode, hover, energy);
                if let Some(panel) = &mut panel {
                    if now >= next_panel {
                        panel_text = panel::content(l, now < key_error_until, fps);
                        next_panel = now + Duration::from_millis(90);
                    }
                    panel.update(hwnd, &panel_text, l.config.topmost);
                }
            } else {
                motion.step(dt, mode, hover);
            }
            if IsIconic(hwnd) == 0 {
                layer.present(&renderer, &motion)?;
                count += 1;
            }
            if now.duration_since(count_at) >= Duration::from_secs(1) {
                fps = (count as f32 / now.duration_since(count_at).as_secs_f32()).round() as u32;
                if std::env::var_os("VELA_FPS_TRACE").is_some() {
                    eprintln!("fps={fps} target={hz} frame={}", layer.size);
                }
                count = 0;
                count_at = now;
            }
        }
    }
}

fn click(link: &Option<Link>, mode: &mut usize, auto: &mut bool) -> io::Result<()> {
    if let Some(l) = link {
        if let Some(command) = l.state.click() {
            Link::send(command)?;
        }
    } else {
        *mode = (*mode + 1) % LABELS.len();
        *auto = false;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adaptive_rate_and_dpi() {
        assert_eq!(cadence(true, 0, 12, 0., 4., false), 12);
        assert_eq!(cadence(true, 1, 12, 0., 4., false), 24);
        assert_eq!(cadence(true, 1, 12, 0.4, 4., false), 60);
        assert_eq!(cadence(true, 3, 12, 0., 4., false), 60);
        assert_eq!(extent(144, 100, true), 576);
        assert_eq!(extent(144, 87, false) % 64, 0);
    }
}
