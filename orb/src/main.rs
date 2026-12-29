#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod live;
mod panel;
mod render;
mod tray;
mod window;
use render::Renderer;
use std::io::BufWriter;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
type Frame = [[f32; 4]; 6];
const LABELS: [&str; 6] = ["待机", "倾听", "思考", "说话", "加载", "错误"];
const PALETTES: [[u32; 4]; 6] = [
    [0x030b31, 0x214be4, 0x70f7ff, 0xa782ff],
    [0x001d31, 0x007eaf, 0x53ffdf, 0x48a1fe],
    [0x23072e, 0x973791, 0xffca80, 0xff597c],
    [0x140632, 0x5424dc, 0x65dbff, 0xef73ff],
    [0x081329, 0x354980, 0xcce5ff, 0x7d9edb],
    [0x330523, 0xb32141, 0xffde95, 0xff5635],
];

fn rgb(c: u32) -> [f32; 4] {
    [
        (c >> 16) as f32 / 255.,
        ((c >> 8) & 255) as f32 / 255.,
        (c & 255) as f32 / 255.,
        0.,
    ]
}

// Only offline previews synthesize a beat. Live mode always supplies a level.
struct Motion {
    frame: Frame,
    speed: f32,
    elapsed: f32,
    theme: usize,
    opacity: f32,
}

impl Motion {
    fn new(size: u32) -> Self {
        let mut frame = [[0.; 4]; 6];
        frame[0] = [0., 0., 1., 2.76 / size as f32];
        frame[1..5].copy_from_slice(&PALETTES[0].map(rgb));
        frame[1][3] = 1.;
        Self {
            frame,
            speed: 0.65,
            elapsed: 0.,
            theme: 0,
            opacity: 1.,
        }
    }

    fn step(&mut self, dt: f32, mode: usize, hover: bool) {
        let s = self.elapsed + dt;
        let beat =
            (0.52 + 0.24 * (s * 6.7).sin() + 0.17 * (s * 12.4).cos() + 0.14 * (s * 19.1).sin())
                .clamp(0., 1.);
        let energy = match mode {
            1 => 0.66 * beat,
            3 => (beat * 1.3).min(1.0) * (0.7 + 0.3 * (s * 2.1).sin()),
            _ => 0.,
        };
        self.animate(dt, mode, hover, energy);
    }

    fn animate(&mut self, dt: f32, mode: usize, hover: bool, energy: f32) {
        self.elapsed += dt;
        let s = self.elapsed;
        let mut target = [[0.; 4]; 6];
        let mut palette = PALETTES[mode];
        if mode < 4 && self.theme > 0 {
            let colors = match self.theme {
                1 => [0x021632, 0x037e9d, 0x86ffdc, 0x3fda9f],
                2 => [0x300d2e, 0xdf4168, 0xffdd87, 0xff823c],
                _ => [0x041935, 0x4085da, 0xf4ffff, 0x97e8ff],
            };
            for i in 0..4 {
                if mode == 0 || i != 2 {
                    palette[i] = colors[i];
                }
            }
        }
        target[1..5].copy_from_slice(&palette.map(rgb));
        target[1][3] = self.opacity;
        if (1..=4).contains(&mode) {
            target[5][mode - 1] = 1.;
        }
        let blend = 1. - (-dt * 5.5).exp();
        for i in 1..6 {
            for j in 0..4 {
                self.frame[i][j] += blend * (target[i][j] - self.frame[i][j]);
            }
        }
        self.speed += blend * ([0.65, 1.12, 1.66, 1.46, 0.97, 0.4][mode] - self.speed);
        let m = &mut self.frame[0];
        m[0] += dt * self.speed;
        m[1] += (1. - (-dt * 15.).exp()) * (energy - m[1]);
        let radius = 1.0 + 0.018 * (1.7 * s).sin() + 0.082 * m[1] + if hover { 0.025 } else { 0. };
        m[2] += (1. - (-dt * 10.).exp()) * (radius - m[2]);
    }
}

// Composite the preview over midnight blue. Native windows retain full alpha.
fn composite(dst: &mut [u8], src: &[u8]) {
    for (out, bgra) in dst.chunks_exact_mut(3).zip(src.chunks_exact(4)) {
        for c in 0..3 {
            out[c] =
                bgra[2 - c].saturating_add(((255 - bgra[3]) as u16 * [7, 12, 27][c] / 255) as u8);
        }
    }
}

fn export(path: &str, animated: bool) -> Result<()> {
    const SIZE: usize = 320;
    let width = if animated { SIZE } else { SIZE * 4 };
    let renderer = pollster::block_on(Renderer::new(SIZE as u32))?;
    let mut pixels = vec![0; SIZE * SIZE * 4];
    let mut image = vec![0; width * SIZE * 3];
    let file = BufWriter::new(std::fs::File::create(path)?);
    let mut encoder = png::Encoder::new(file, width as u32, SIZE as u32);
    encoder.set_color(png::ColorType::Rgb);
    encoder.set_depth(png::BitDepth::Eight);
    encoder.set_compression(png::Compression::Fast);
    let fps = 24;
    let n = 12 * fps;
    if animated {
        encoder.set_animated(n, 0)?;
        encoder.set_frame_delay(1, fps as u16)?;
    }
    let mut writer = encoder.write_header()?;
    let mut motion = Motion::new(SIZE as u32);
    for i in 0..n {
        let mode = (i / (3 * fps)) as usize;
        motion.step(1. / fps as f32, mode, false);
        if !animated && i % (3 * fps) != 2 * fps {
            continue;
        }
        renderer.draw(&motion.frame, &mut pixels)?;
        let x = if animated { 0 } else { mode * SIZE * 3 };
        for (out, row) in image
            .chunks_exact_mut(width * 3)
            .zip(pixels.chunks_exact(SIZE * 4))
        {
            composite(&mut out[x..x + SIZE * 3], row);
        }
        if animated {
            writer.write_image_data(&image)?;
        }
    }
    if !animated {
        writer.write_image_data(&image)?;
    }
    writer.finish()?;
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    match args.as_slice() {
        [flag, path] if flag == "--sheet" || flag == "--animation" => {
            export(path, flag == "--animation")
        }
        [] | [_] if args.is_empty() || args[0] == "--live" => {
            if let Err(err) = window::run(!args.is_empty()) {
                window::alert(&err.to_string());
                return Err(err);
            }
            Ok(())
        }
        _ => Err("Usage: vela-orb [--live | --sheet output.png | --animation loop.apng]".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn transitions_are_continuous_and_bounded() {
        let mut m = Motion::new(384);
        for mode in [1, 2, 3, 4, 5, 0] {
            let before = m.frame;
            m.step(0., mode, true);
            assert_eq!(before, m.frame);
            for _ in 0..200 {
                m.step(1. / 60., mode, true);
                assert!((0.0..=1.).contains(&m.frame[0][1]));
                assert!((0.97..1.15).contains(&m.frame[0][2]));
            }
            assert!((m.frame[1][0] - rgb(PALETTES[mode][0])[0]).abs() < 0.001);
        }
    }

    #[test]
    fn composite_uses_premultiplied_bgra() {
        let mut rgb = [0; 6];
        composite(&mut rgb, &[0, 0, 0, 0, 15, 40, 80, 255]);
        assert_eq!(rgb, [7, 12, 27, 80, 40, 15]);
    }

    #[test]
    #[ignore = "requires a graphics adapter"]
    fn render_all_states() -> Result<()> {
        let renderer = pollster::block_on(Renderer::new(384))?;
        let mut motion = Motion::new(384);
        let mut pixels = vec![0; 384 * 384 * 4];
        let mut last = pixels.clone();
        for mode in 0..LABELS.len() {
            for _ in 0..60 {
                motion.step(1. / 60., mode, false);
            }
            renderer.draw(&motion.frame, &mut pixels)?;
            assert_eq!(&pixels[..4], &[0, 0, 0, 0]);
            assert_eq!(pixels[4 * (192 * 384 + 192) + 3], 255);
            assert!(pixels
                .chunks_exact(4)
                .all(|p| p[..3].iter().all(|&c| c <= p[3])));
            assert!(pixels.iter().zip(&last).filter(|(a, b)| a != b).count() > 50000);
            std::mem::swap(&mut last, &mut pixels);
        }
        Ok(())
    }
}
