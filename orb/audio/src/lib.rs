//! Private Vela audio ABI. One owner serializes API calls and closes exactly once.
//! Each device lives exclusively on its own COM thread. Simulation needs no device.
mod engine;
mod wasapi;

use engine::{Engine, Event, Packet};
use std::{
    ffi::{c_char, CStr},
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc::sync_channel,
        Arc, Mutex, MutexGuard,
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};

struct Stream {
    state: Mutex<Engine>,
    stop: AtomicBool,
    alive: AtomicBool,
}
impl Stream {
    fn lock(&self) -> MutexGuard<'_, Engine> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }
}

pub struct Handle {
    stream: Arc<Stream>,
    thread: Option<JoinHandle<()>>,
}

impl Drop for Handle {
    fn drop(&mut self) {
        self.stream.stop.store(true, Ordering::Release);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

unsafe fn write_text(buffer: *mut u8, size: usize, text: &str) -> i32 {
    let n = text.len();
    if size <= n || buffer.is_null() {
        return -(n as i32) - 1;
    }
    std::ptr::copy_nonoverlapping(text.as_ptr(), buffer, n);
    *buffer.add(n) = 0;
    n as i32
}

#[no_mangle]
pub extern "C" fn vela_audio_version() -> u32 {
    1
}

/// # Safety
/// The caller passes a writable buffer of size bytes. A negative result is
/// minus the required capacity, including the terminating byte.
#[no_mangle]
pub unsafe extern "C" fn vela_endpoints(buffer: *mut u8, size: usize) -> i32 {
    let devices = thread::Builder::new()
        .name("vela-device-list".into())
        .spawn(wasapi::endpoints)
        .ok()
        .and_then(|t| t.join().ok());
    let json = match devices {
        Some(Ok(items)) => items,
        Some(Err(e)) => serde_json::json!({"error": e.to_string()}).to_string(),
        None => r#"{"error":"Device enumeration failed"}"#.to_owned(),
    };
    write_text(buffer, size, &json)
}

/// # Safety
/// Device IDs must be NUL-terminated UTF-8. error must be writable for size bytes.
/// Every successful return must be paired with one call to vela_close.
#[no_mangle]
pub unsafe extern "C" fn vela_open(
    mic: *const c_char,
    speaker: *const c_char,
    simulate: u32,
    error: *mut u8,
    size: usize,
) -> *mut Handle {
    let open = || -> Result<Handle, String> {
        let shared = Arc::new(Stream {
            state: Mutex::new(Engine::new()),
            stop: AtomicBool::new(false),
            alive: AtomicBool::new(true),
        });
        let mut handle = Handle {
            stream: shared.clone(),
            thread: None,
        };
        if simulate != 0 {
            return Ok(handle);
        }
        let endpoint = |p: *const c_char| {
            if p.is_null() {
                return Err("Missing device ID".to_owned());
            }
            CStr::from_ptr(p)
                .to_str()
                .map(String::from)
                .map_err(|e| e.to_string())
        };
        let (input, output) = (endpoint(mic)?, endpoint(speaker)?);
        let (ready, rx) = sync_channel(1);
        handle.thread = Some(
            thread::Builder::new()
                .name("vela-wasapi".into())
                .spawn(move || {
                    let result = std::panic::catch_unwind(|| {
                        wasapi::serve(shared.clone(), input, output, &ready)
                    });
                    shared.alive.store(false, Ordering::Release);
                    if let Ok(Err(e)) = result {
                        let _ = ready.try_send(Err(e));
                    }
                })
                .map_err(|e| e.to_string())?,
        );
        rx.recv()
            .map_err(|e| e.to_string())?
            .map_err(|e| e.to_string())?;
        Ok(handle)
    };
    match open() {
        Ok(handle) => Box::into_raw(Box::new(handle)),
        Err(e) => {
            write_text(error, size, &e);
            std::ptr::null_mut()
        }
    }
}

/// # Safety
/// h is the unique handle returned by vela_open. No concurrent calls may remain.
#[no_mangle]
pub unsafe extern "C" fn vela_close(h: *mut Handle) {
    if !h.is_null() {
        drop(Box::from_raw(h));
    }
}

#[no_mangle]
pub extern "C" fn vela_active(h: &Handle) -> u32 {
    h.stream.alive.load(Ordering::Acquire) as u32
}

#[no_mangle]
pub extern "C" fn vela_reset(h: &Handle, key: u64) {
    h.stream.lock().reset(key, Instant::now());
}
#[no_mangle]
pub extern "C" fn vela_pause(h: &Handle, value: u32) {
    h.stream.lock().pause(value != 0);
}
#[no_mangle]
pub extern "C" fn vela_staged(h: &Handle) -> u32 {
    h.stream.lock().ready() as u32
}
#[no_mangle]
pub extern "C" fn vela_finish(h: &Handle, key: u64) {
    h.stream.lock().finish(key);
}

/// # Safety
/// samples points to n readable mono float samples at 24 kHz. Not retained.
#[no_mangle]
pub unsafe extern "C" fn vela_append(
    h: &Handle,
    key: u64,
    tag: u64,
    samples: *const f32,
    n: usize,
) -> i32 {
    if samples.is_null() || n == 0 || n > 24_000 * 120 {
        return -2;
    }
    let space = h.stream.lock().capacity(key);
    if space != 1 {
        return space;
    }
    // Copy outside the lock, then re-check the generation at the commit point.
    let clip = std::slice::from_raw_parts(samples, n).to_vec();
    h.stream.lock().append(key, tag, clip)
}

#[no_mangle]
pub extern "C" fn vela_event(h: &Handle, tag: &mut u64, age: &mut f64) -> u32 {
    let now = Instant::now();
    if let Some((when, event)) = h.stream.lock().event(now) {
        *age = now.duration_since(when).as_secs_f64();
        match event {
            Event::First => 1,
            Event::Phrase(id) => {
                *tag = id;
                2
            }
            Event::End => 3,
        }
    } else {
        0
    }
}

/// # Safety
/// out points to at least 512 writable floats. Returns the sample count:
/// 512 = capture, 240 = playback reference, -1 = gap, 0 = empty.
#[no_mangle]
pub unsafe extern "C" fn vela_next(h: &Handle, out: *mut f32) -> i32 {
    if out.is_null() {
        return -1;
    }
    let packet = h.stream.lock().pop();
    let samples: &[f32] = match &packet {
        Ok(Some(Packet::Capture(x))) => x,
        Ok(Some(Packet::Reference(x))) => x,
        Ok(None) => return 0,
        Err(_) => return -1,
    };
    std::ptr::copy_nonoverlapping(samples.as_ptr(), out, samples.len());
    samples.len() as i32
}

/// # Safety
/// Only for virtual handles, x points to n readable or writable floats.
#[no_mangle]
pub unsafe extern "C" fn vela_simulate(
    h: &Handle,
    x: *mut f32,
    n: usize,
    play: u32,
    delay_ms: u32,
) -> u32 {
    if h.thread.is_some() || x.is_null() || n > 96000 {
        return 0;
    }
    let x = std::slice::from_raw_parts_mut(x, n);
    if play != 0 {
        h.stream
            .lock()
            .render(x, Instant::now() + Duration::from_millis(delay_ms as u64));
    } else {
        h.stream.lock().capture(x);
    }
    1
}
