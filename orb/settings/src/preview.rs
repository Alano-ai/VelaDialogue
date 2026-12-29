//! Optional build-time UI test harness. Only the synthetic IPC fixture enables this.
use super::*;
use std::fs::File;
use std::path::PathBuf;
use std::time::Duration;

#[derive(Default)]
pub struct Preview {
    wait: usize,
    pending: bool,
}

pub fn update(app: &mut App, ctx: &Context) {
    if app.init["test_fixture"] != true {
        return;
    }
    let Some(path) = std::env::var_os("VELA_DEMO_SHOTS") else {
        return;
    };
    let folder = PathBuf::from(path);
    if app.busy {
        return;
    }
    ctx.request_repaint_after(Duration::from_millis(62));
    app.preview.wait += 1;
    if app.preview.wait > 4 && !app.preview.pending {
        app.preview.pending = true;
        ctx.send_viewport_cmd(ViewportCommand::Screenshot(Default::default()));
    }
    let image = ctx.input(|i| {
        i.events.iter().find_map(|e| {
            if let Event::Screenshot { image, .. } = e {
                Some(image.clone())
            } else {
                None
            }
        })
    });
    if let Some(img) = image {
        let filename = folder.join(format!("{}.png", NAV[app.page].0));
        let writer = File::create(filename).unwrap();
        let mut encoder = png::Encoder::new(writer, img.size[0] as u32, img.size[1] as u32);
        encoder.set_color(png::ColorType::Rgba);
        encoder.set_depth(png::BitDepth::Eight);
        let mut stream = encoder.write_header().unwrap();
        let data: Vec<u8> = img.pixels.iter().flat_map(|px| px.to_array()).collect();
        stream.write_image_data(&data).unwrap();
        app.preview = Preview::default();
        if app.page + 1 == NAV.len() {
            ctx.send_viewport_cmd(ViewportCommand::Close);
        } else {
            app.page += 1;
        }
    }
}
