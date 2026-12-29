//! Shared-mode WASAPI, with format conversion performed by the audio service.
//! COM pointers stay on the one MTA thread where they were created.
use crate::{engine::OUTPUT, Stream};
use std::ptr;
use std::sync::{atomic::Ordering, mpsc::SyncSender, Arc};
use std::time::{Duration, Instant};
use windows::{
    core::{Error, Result, HSTRING},
    Win32::{
        Devices::FunctionDiscovery::PKEY_Device_FriendlyName,
        Foundation::{CloseHandle, E_FAIL, HANDLE, WAIT_FAILED, WAIT_TIMEOUT},
        Media::Audio::*,
        System::{
            Com::{
                CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_ALL,
                COINIT_MULTITHREADED, STGM_READ,
            },
            Threading::{CreateEventW, WaitForMultipleObjects},
        },
    },
};

struct Apartment;
impl Apartment {
    fn enter() -> Result<Self> {
        unsafe {
            CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
        }
        Ok(Self)
    }
}
impl Drop for Apartment {
    fn drop(&mut self) {
        unsafe {
            CoUninitialize();
        }
    }
}

struct Handle(HANDLE);
impl Drop for Handle {
    fn drop(&mut self) {
        unsafe {
            let _ = CloseHandle(self.0);
        }
    }
}

fn enumerator() -> Result<IMMDeviceEnumerator> {
    unsafe { CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL) }
}

pub fn endpoints() -> Result<String> {
    let _apt = Apartment::enter()?;
    let enumerator = enumerator()?;
    let mut list = vec![];
    for (flow, kind) in [(eCapture, "microphone"), (eRender, "speaker")] {
        unsafe {
            let devices = enumerator.EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE)?;
            for i in 0..devices.GetCount()? {
                let device = devices.Item(i)?;
                let id = device.GetId()?;
                let key = id.to_string();
                CoTaskMemFree(Some(id.0.cast()));
                let Ok(key) = key else { continue };
                let name = device
                    .OpenPropertyStore(STGM_READ)
                    .and_then(|s| s.GetValue(&PKEY_Device_FriendlyName))
                    .map(|v| v.to_string())
                    .unwrap_or_else(|_| key.clone());
                list.push(serde_json::json!({"kind": kind, "id": key, "name": name}));
            }
        }
    }
    Ok(serde_json::Value::Array(list).to_string())
}

struct Client {
    client: IAudioClient,
    event: Handle,
}

impl Client {
    fn new(devices: &IMMDeviceEnumerator, flow: EDataFlow, id: &str, rate: u32) -> Result<Self> {
        unsafe {
            let device = if id.is_empty() {
                devices.GetDefaultAudioEndpoint(flow, eConsole)?
            } else {
                devices.GetDevice(&HSTRING::from(id))?
            };
            let client: IAudioClient = device.Activate(CLSCTX_ALL, None)?;
            let fmt = WAVEFORMATEX {
                wFormatTag: 3,
                nChannels: 1,
                nSamplesPerSec: rate,
                nAvgBytesPerSec: rate * 4,
                nBlockAlign: 4,
                wBitsPerSample: 32,
                cbSize: 0,
            };
            let flags = AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
                | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY
                | AUDCLNT_STREAMFLAGS_EVENTCALLBACK;
            // Zero requests the shared engine period. The driver owns resampling.
            client.Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 0, 0, &fmt, None)?;
            let event = Handle(CreateEventW(None, false, false, None)?);
            client.SetEventHandle(event.0)?;
            Ok(Self { client, event })
        }
    }
}
impl Drop for Client {
    fn drop(&mut self) {
        unsafe {
            let _ = self.client.Stop();
        }
    }
}

pub fn serve(
    shared: Arc<Stream>,
    mic_id: String,
    out_id: String,
    ready: &SyncSender<Result<()>>,
) -> Result<()> {
    let _apt = Apartment::enter()?;
    let devices = enumerator()?;
    let out = Client::new(&devices, eRender, &out_id, 24_000)?;
    let mic = Client::new(&devices, eCapture, &mic_id, 16_000)?;
    unsafe {
        let play: IAudioRenderClient = out.client.GetService()?;
        let record: IAudioCaptureClient = mic.client.GetService()?;
        let capacity = out.client.GetBufferSize()?;
        let latency = out
            .client
            .GetStreamLatency()
            .unwrap_or_default()
            .clamp(0, 2_000_000) as u64;
        let handles = [out.event.0, mic.event.0];
        let mut last_capture = Instant::now();
        let mut last_render = last_capture;
        let mut first = true;
        out.client.Start()?;
        mic.client.Start()?;
        let _ = ready.send(Ok(()));
        while !shared.stop.load(Ordering::Acquire) {
            let event = WaitForMultipleObjects(&handles, false, 40);
            if event == WAIT_FAILED {
                return Err(Error::from_win32());
            }
            if last_capture.elapsed() > Duration::from_secs(2)
                || last_render.elapsed() > Duration::from_secs(2)
            {
                return Err(Error::new(E_FAIL, "Audio device stopped delivering data"));
            }
            if event == WAIT_TIMEOUT {
                continue;
            }
            let mut padding = out.client.GetCurrentPadding()?;
            let target = capacity.min(2 * OUTPUT as u32);
            while padding < target {
                let frames = (target - padding).min(OUTPUT as u32);
                let samples = play.GetBuffer(frames)?.cast::<f32>();
                if samples.is_null() {
                    return Err(Error::from(E_FAIL));
                }
                let dac = Instant::now()
                    + Duration::from_nanos(latency * 100)
                    + Duration::from_secs_f64(padding as f64 / 24_000.);
                shared.lock().render(
                    std::slice::from_raw_parts_mut(samples, frames as usize),
                    dac,
                );
                play.ReleaseBuffer(frames, 0)?;
                padding += frames;
                last_render = Instant::now();
            }
            while record.GetNextPacketSize()? != 0 && !shared.stop.load(Ordering::Acquire) {
                let (mut data, mut n, mut flags) = (ptr::null_mut(), 0u32, 0u32);
                record.GetBuffer(&mut data, &mut n, &mut flags, None, None)?;
                if n == 0 {
                    break;
                }
                {
                    let mut engine = shared.lock();
                    if !first && flags & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY.0 as u32 != 0 {
                        engine.discontinuity();
                    }
                    if data.is_null() || flags & AUDCLNT_BUFFERFLAGS_SILENT.0 as u32 != 0 {
                        let silence = [0.; 512];
                        let mut left = n as usize;
                        while left > 0 {
                            let k = left.min(silence.len());
                            engine.capture(&silence[..k]);
                            left -= k;
                        }
                    } else {
                        engine.capture(std::slice::from_raw_parts(data.cast::<f32>(), n as usize));
                    }
                }
                record.ReleaseBuffer(n)?;
                last_capture = Instant::now();
                first = false;
            }
        }
    }
    Ok(())
}
