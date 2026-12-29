//! DirectComposition presents a premultiplied DX12 swap chain without CPU pixel copies.
//! Vulkan + DIB stays available for compatibility and for off-screen exports.
use crate::{Frame, Result};
use std::sync::mpsc;
use wgpu::*;
use windows::{
    core::Interface,
    Win32::{
        Foundation::HWND,
        Graphics::DirectComposition::{
            DCompositionCreateDevice, IDCompositionDevice, IDCompositionTarget, IDCompositionVisual,
        },
    },
};

struct Composition {
    surface: Surface<'static>,
    config: SurfaceConfiguration,
    _visual: IDCompositionVisual,
    _target: IDCompositionTarget,
    desktop: IDCompositionDevice,
}

impl Composition {
    unsafe fn new(instance: &Instance, hwnd: HWND, size: u32) -> Result<Self> {
        let desktop: IDCompositionDevice = DCompositionCreateDevice(None)?;
        let target = desktop.CreateTargetForHwnd(hwnd, true)?;
        let visual = desktop.CreateVisual()?;
        target.SetRoot(&visual)?;
        // wgpu retains a reference to the Visual. The caller owns the HWND and
        // drops this renderer before destroying the window.
        let surface = instance
            .create_surface_unsafe(SurfaceTargetUnsafe::CompositionVisual(visual.as_raw()))?;
        let config = SurfaceConfiguration {
            usage: TextureUsages::RENDER_ATTACHMENT,
            format: TextureFormat::Bgra8Unorm,
            width: size,
            height: size,
            present_mode: PresentMode::Fifo,
            desired_maximum_frame_latency: 2,
            alpha_mode: CompositeAlphaMode::PreMultiplied,
            view_formats: vec![],
        };
        Ok(Self {
            surface,
            config,
            _visual: visual,
            _target: target,
            desktop,
        })
    }

    fn configure(&mut self, device: &Device, size: u32) -> Result<()> {
        self.config.width = size;
        self.config.height = size;
        self.surface.configure(device, &self.config);
        unsafe {
            self.desktop.Commit()?;
        }
        Ok(())
    }

    fn acquire(&self, device: &Device) -> Result<Option<SurfaceTexture>> {
        match self.surface.get_current_texture() {
            Ok(image) => Ok(Some(image)),
            Err(SurfaceError::Timeout) => Ok(None),
            Err(SurfaceError::Lost | SurfaceError::Outdated) => {
                self.surface.configure(device, &self.config);
                unsafe {
                    self.desktop.Commit()?;
                }
                Ok(None)
            }
            Err(e) => Err(e.into()),
        }
    }
}

struct Readback {
    texture: Texture,
    view: TextureView,
    staging: Buffer,
    size: u32,
}

impl Readback {
    fn new(device: &Device, size: u32) -> Self {
        assert!(size > 0 && size % 64 == 0);
        let texture = device.create_texture(&TextureDescriptor {
            label: Some("Vela premultiplied BGRA"),
            size: Extent3d {
                width: size,
                height: size,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: TextureDimension::D2,
            format: TextureFormat::Bgra8Unorm,
            view_formats: &[],
            usage: TextureUsages::RENDER_ATTACHMENT | TextureUsages::COPY_SRC,
        });
        let view = texture.create_view(&Default::default());
        let staging = device.create_buffer(&BufferDescriptor {
            label: None,
            size: u64::from(size * size * 4),
            usage: BufferUsages::MAP_READ | BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        Self {
            texture,
            view,
            staging,
            size,
        }
    }
}

enum Target {
    Surface(Composition),
    Bitmap(Readback),
}

pub struct Renderer {
    target: Target,
    device: Device,
    queue: Queue,
    pipeline: RenderPipeline,
    params: Buffer,
    group: BindGroup,
}

impl Renderer {
    pub async fn new(size: u32) -> Result<Self> {
        Self::make(size, None).await
    }

    /// The window is owned by the render loop until the surface is dropped.
    pub unsafe fn direct(size: u32, hwnd: windows_sys::Win32::Foundation::HWND) -> Result<Self> {
        pollster::block_on(Self::make(size, Some(HWND(hwnd))))
    }

    async fn make(size: u32, hwnd: Option<HWND>) -> Result<Self> {
        let instance = Instance::new(&InstanceDescriptor {
            backends: if hwnd.is_some() {
                Backends::DX12
            } else {
                Backends::VULKAN | Backends::DX12
            },
            ..Default::default()
        });
        let surface = hwnd
            .map(|h| unsafe { Composition::new(&instance, h, size) })
            .transpose()?;
        let adapter = instance
            .request_adapter(&RequestAdapterOptions {
                power_preference: PowerPreference::LowPower,
                compatible_surface: surface.as_ref().map(|x| &x.surface),
                ..Default::default()
            })
            .await?;
        let info = adapter.get_info();
        if let Some(c) = &surface {
            let caps = c.surface.get_capabilities(&adapter);
            if !caps
                .alpha_modes
                .contains(&CompositeAlphaMode::PreMultiplied)
                || !caps.formats.contains(&TextureFormat::Bgra8Unorm)
                || info.device_type == DeviceType::Cpu
            {
                return Err("No GPU-backed transparent DX12 surface".into());
            }
        }
        let (device, queue) = adapter.request_device(&DeviceDescriptor::default()).await?;
        device.push_error_scope(ErrorFilter::Validation);
        let shader = device.create_shader_module(include_wgsl!("orb.wgsl"));
        let pipeline = device.create_render_pipeline(&RenderPipelineDescriptor {
            label: Some("Vela glass"),
            layout: None,
            vertex: VertexState {
                module: &shader,
                entry_point: Some("vertex"),
                buffers: &[],
                compilation_options: Default::default(),
            },
            primitive: PrimitiveState::default(),
            depth_stencil: None,
            multisample: MultisampleState::default(),
            fragment: Some(FragmentState {
                module: &shader,
                entry_point: Some("fragment"),
                compilation_options: Default::default(),
                targets: &[Some(TextureFormat::Bgra8Unorm.into())],
            }),
            multiview: None,
            cache: None,
        });
        if let Some(err) = device.pop_error_scope().await {
            return Err(err.into());
        }
        let params = device.create_buffer(&BufferDescriptor {
            label: None,
            size: std::mem::size_of::<Frame>() as u64,
            usage: BufferUsages::UNIFORM | BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let group = device.create_bind_group(&BindGroupDescriptor {
            label: None,
            layout: &pipeline.get_bind_group_layout(0),
            entries: &[BindGroupEntry {
                binding: 0,
                resource: params.as_entire_binding(),
            }],
        });
        let target = if let Some(mut c) = surface {
            c.configure(&device, size)?;
            Target::Surface(c)
        } else {
            Target::Bitmap(Readback::new(&device, size))
        };
        eprintln!(
            "{} ({:?}) {}",
            info.name,
            info.backend,
            if hwnd.is_some() {
                "DirectComposition"
            } else {
                "DIB"
            }
        );
        Ok(Self {
            target,
            device,
            queue,
            pipeline,
            params,
            group,
        })
    }

    pub fn resize(&mut self, size: u32) -> Result<()> {
        match &mut self.target {
            Target::Surface(c) => c.configure(&self.device, size)?,
            Target::Bitmap(b) => *b = Readback::new(&self.device, size),
        }
        Ok(())
    }

    fn encode(&self, frame: &Frame, view: &TextureView) -> CommandEncoder {
        self.queue
            .write_buffer(&self.params, 0, bytemuck::bytes_of(frame));
        let mut cmds = self.device.create_command_encoder(&Default::default());
        {
            let mut pass = cmds.begin_render_pass(&RenderPassDescriptor {
                label: None,
                color_attachments: &[Some(RenderPassColorAttachment {
                    view,
                    resolve_target: None,
                    ops: Operations {
                        load: LoadOp::Clear(Color::TRANSPARENT),
                        store: StoreOp::Store,
                    },
                })],
                ..Default::default()
            });
            pass.set_pipeline(&self.pipeline);
            pass.set_bind_group(0, &self.group, &[]);
            pass.draw(0..3, 0..1);
        }
        cmds
    }

    pub fn present(&self, frame: &Frame) -> Result<()> {
        let Target::Surface(c) = &self.target else {
            return Err("No composition target".into());
        };
        let Some(image) = c.acquire(&self.device)? else {
            return Ok(());
        };
        let view = image.texture.create_view(&Default::default());
        let cmds = self.encode(frame, &view);
        self.queue.submit([cmds.finish()]);
        image.present();
        Ok(())
    }

    pub fn draw(&self, frame: &Frame, dst: &mut [u8]) -> Result<()> {
        let Target::Bitmap(b) = &self.target else {
            return Err("No bitmap target".into());
        };
        let mut cmds = self.encode(frame, &b.view);
        cmds.copy_texture_to_buffer(
            b.texture.as_image_copy(),
            TexelCopyBufferInfo {
                buffer: &b.staging,
                layout: TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(b.size * 4),
                    rows_per_image: None,
                },
            },
            b.texture.size(),
        );
        self.queue.submit([cmds.finish()]);
        let slice = b.staging.slice(..);
        let (tx, rx) = mpsc::sync_channel(1);
        slice.map_async(MapMode::Read, move |r| {
            let _ = tx.send(r);
        });
        self.device.poll(PollType::Wait)?;
        rx.recv()??;
        dst.copy_from_slice(&slice.get_mapped_range());
        b.staging.unmap();
        Ok(())
    }
}
