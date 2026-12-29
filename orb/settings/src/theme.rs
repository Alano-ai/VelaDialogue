use super::*;
use std::{env, fs, path::PathBuf};

pub const BASE: Color32 = Color32::from_rgb(18, 23, 35);
pub const RAIL: Color32 = Color32::from_rgb(13, 17, 28);
pub const CARD: Color32 = Color32::from_rgb(26, 33, 48);
pub const FIELD: Color32 = Color32::from_rgb(18, 24, 37);
pub const EDGE: Color32 = Color32::from_rgb(47, 58, 76);
pub const MUTED: Color32 = Color32::from_rgb(157, 172, 194);
pub const INK: Color32 = Color32::from_rgb(235, 241, 250);
pub const ACCENT: Color32 = Color32::from_rgb(101, 228, 203);
pub const TINT: Color32 = Color32::from_rgb(27, 58, 63);
pub const ERROR: Color32 = Color32::from_rgb(255, 150, 142);
pub const BLUE: Color32 = Color32::from_rgb(135, 172, 255);

pub fn install(ctx: &Context) {
    let mut fonts = FontDefinitions::default();
    let dir =
        PathBuf::from(env::var_os("WINDIR").unwrap_or_else(|| "C:/Windows".into())).join("Fonts");
    for font in [
        "msyh.ttc",
        "msyh.ttf",
        "Deng.ttf",
        "simhei.ttf",
        "simsun.ttc",
        "NotoSansSC-VF.ttf",
    ] {
        if let Ok(data) = fs::read(dir.join(font)) {
            fonts
                .font_data
                .insert("han".into(), FontData::from_owned(data).into());
            for family in [FontFamily::Proportional, FontFamily::Monospace] {
                fonts
                    .families
                    .entry(family)
                    .or_default()
                    .insert(0, "han".into());
            }
            break;
        }
    }
    ctx.set_fonts(fonts);
    ctx.set_visuals(Visuals::dark());
    ctx.style_mut(|style| {
        let v = &mut style.visuals;
        v.panel_fill = BASE;
        v.window_fill = CARD;
        v.window_stroke = Stroke::new(1., EDGE);
        v.extreme_bg_color = FIELD;
        v.faint_bg_color = EDGE;
        v.override_text_color = Some(INK);
        v.selection.bg_fill = TINT;
        v.selection.stroke = Stroke::new(1., ACCENT);
        v.widgets.inactive.weak_bg_fill = FIELD;
        v.widgets.inactive.bg_fill = EDGE;
        v.widgets.inactive.bg_stroke = Stroke::new(1., EDGE);
        v.widgets.inactive.fg_stroke = Stroke::new(1.4, MUTED);
        v.widgets.hovered.weak_bg_fill = Color32::from_rgb(36, 53, 71);
        v.widgets.hovered.bg_stroke = Stroke::new(1., ACCENT);
        v.widgets.active.bg_stroke = Stroke::new(1., ACCENT);
        v.widgets.active.fg_stroke = Stroke::new(1., ACCENT);
        for state in [
            &mut v.widgets.inactive,
            &mut v.widgets.hovered,
            &mut v.widgets.active,
            &mut v.widgets.open,
        ] {
            state.corner_radius = CornerRadius::same(7);
        }
        style.spacing.item_spacing = vec2(10., 7.);
        style.spacing.interact_size.y = 32.;
        style.spacing.button_padding = vec2(13., 6.);
        style.spacing.combo_height = 260.;
        style.spacing.scroll.bar_width = 5.;
        for kind in [TextStyle::Button, TextStyle::Body] {
            style.text_styles.insert(kind, FontId::proportional(14.));
        }
    });
}

pub fn as_text(v: &Value) -> &str {
    v.as_str().unwrap_or_default()
}
pub fn text(label: impl Into<String>, size: f32, color: Color32) -> RichText {
    RichText::new(label).size(size).color(color)
}

pub fn button(ui: &mut Ui, title: &str, primary: bool) -> Response {
    let (fill, ink) = if primary { (ACCENT, RAIL) } else { (CARD, INK) };
    ui.add(
        Button::new(text(title, 14., ink))
            .corner_radius(8)
            .fill(fill)
            .stroke(if primary {
                Stroke::NONE
            } else {
                Stroke::new(1., EDGE)
            })
            .min_size(vec2(if primary { 112. } else { 78. }, 34.)),
    )
}

pub fn group(ui: &mut Ui, f: impl FnOnce(&mut Ui)) {
    Frame::new()
        .fill(CARD)
        .corner_radius(13)
        .stroke(Stroke::new(1., EDGE))
        .inner_margin(Margin::symmetric(18, 13))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            f(ui);
        });
    ui.add_space(5.);
}
pub fn rule(ui: &mut Ui) {
    let (r, _) = ui.allocate_exact_size(vec2(ui.available_width(), 1.), Sense::hover());
    ui.painter()
        .line_segment([r.left_center(), r.right_center()], (1., EDGE));
}
pub fn row(ui: &mut Ui, name: &str, f: impl FnOnce(&mut Ui)) {
    ui.push_id(name, |ui| {
        ui.horizontal(|ui| {
            ui.add_sized(
                [105., 32.],
                Label::new(text(name, 14., MUTED)).halign(Align::Min),
            );
            f(ui);
        });
    });
}

pub fn combo(ui: &mut Ui, label: &str, v: &mut Value, choices: &[(&str, &str)]) -> bool {
    let before = v.clone();
    let shown = choices
        .iter()
        .find(|(key, _)| *key == as_text(v))
        .map(|(_, s)| *s)
        .unwrap_or("自定义");
    ComboBox::from_id_salt(label)
        .selected_text(shown)
        .width(ui.available_width().min(295.))
        .show_ui(ui, |ui| {
            for (k, t) in choices {
                ui.selectable_value(v, json!(k), *t);
            }
        });
    *v != before
}

pub fn field(ui: &mut Ui, value: &mut Value, hint: &str, width: f32) -> Response {
    let mut s = as_text(value).to_string();
    let r = ui.add(
        TextEdit::singleline(&mut s)
            .desired_width((width - 18.).max(36.))
            .margin(Margin::symmetric(9, 6))
            .hint_text(hint),
    );
    if r.changed() {
        *value = json!(s);
    }
    r
}

pub fn range(ui: &mut Ui, label: &str, v: &mut Value, lo: i64, hi: i64, suffix: &str) {
    let mut n = v.as_i64().unwrap_or(lo);
    row(ui, label, |ui| {
        ui.spacing_mut().slider_width = (ui.available_width() - 95.).clamp(105., 330.);
        if ui
            .add(Slider::new(&mut n, lo..=hi).suffix(suffix).integer())
            .changed()
        {
            *v = json!(n);
        }
    });
}

pub fn switch(ui: &mut Ui, title: &str, help: &str, v: &mut Value) {
    ui.horizontal(|ui| {
        let size = vec2(
            (ui.available_width() - 60.).max(80.),
            if help.is_empty() { 31. } else { 46. },
        );
        ui.allocate_ui_with_layout(size, Layout::top_down(Align::Min), |ui| {
            ui.spacing_mut().item_spacing.y = 2.;
            ui.label(text(title, 15., INK));
            if !help.is_empty() {
                ui.label(text(help, 13., MUTED));
            }
        });
        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
            let (r, mut resp) = ui.allocate_exact_size(vec2(40., 22.), Sense::click());
            let mut on = v.as_bool().unwrap_or(false);
            if resp.clicked() {
                on = !on;
                *v = json!(on);
                resp.mark_changed();
            }
            resp.widget_info(|| {
                WidgetInfo::selected(WidgetType::Checkbox, ui.is_enabled(), on, title)
            });
            let x = ui.ctx().animate_bool(resp.id, on);
            let col = if on {
                ACCENT
            } else {
                Color32::from_rgb(70, 82, 104)
            };
            ui.painter().rect_filled(r, 11, col);
            ui.painter().circle_filled(
                pos2(r.left() + 11. + x * 18., r.center().y),
                8.,
                if on { RAIL } else { INK },
            );
            resp.on_hover_cursor(CursorIcon::PointingHand);
        });
    });
}

pub fn icon() -> IconData {
    let mut rgba = vec![0; 64 * 64 * 4];
    for y in 0..64 {
        for x in 0..64 {
            let a = (x as f32 - 31.5) / 31.;
            let b = (y as f32 - 31.5) / 31.;
            let r = a.hypot(b);
            if r <= 1. {
                let glow = (1. - ((b - 0.34 * (a * 3.).sin()) * 2.2).abs()).max(0.);
                let i = 4 * (x + y * 64);
                rgba[i..i + 4].copy_from_slice(&[
                    (78. + 64. * a + glow * 68.) as u8,
                    (89. - 52. * b + glow * 122.) as u8,
                    244,
                    255,
                ]);
            }
        }
    }
    IconData {
        rgba,
        width: 64,
        height: 64,
    }
}

/// Layered luminous curves echo the color of the actual floating renderer.
pub fn sphere(p: &Painter, c: Pos2, r: f32, color: &str) {
    let (lo, hi, hot) = match color {
        "sunset" => ([86., 27., 85.], [240., 78., 86.], [255., 208., 118.]),
        "ocean" => ([12., 40., 79.], [10., 156., 164.], [138., 255., 209.]),
        "ice" => ([36., 68., 126.], [77., 160., 240.], [227., 253., 255.]),
        _ => ([32., 32., 120.], [91., 83., 243.], [94., 244., 255.]),
    };
    for j in (1..=10).rev() {
        p.circle_filled(
            c,
            r * (1. + j as f32 * 0.045),
            Color32::from_rgba_unmultiplied(85, 141, 250, 4),
        );
    }
    let mix = |a: [f32; 3], b: [f32; 3], t: f32| {
        let chan = |i: usize| (a[i] * (1. - t) + b[i] * t) as u8;
        Color32::from_rgb(chan(0), chan(1), chan(2))
    };
    for i in 0..36 {
        let t = i as f32 / 36.;
        p.circle_filled(
            c + vec2(-0.18 * r * t, -0.42 * r * t),
            r * (1. - t),
            mix(lo, hi, (t * 2.).min(1.)),
        );
    }
    for j in 0..14 {
        let t = j as f32 / 14.;
        let pts = (0..=48)
            .map(|i| {
                let a = (i as f32 / 24. - 1.) * 0.94;
                c + vec2(
                    a * r,
                    (0.31 * (a * 3.4 + t * 1.4).sin() - 0.23 + t * 0.32)
                        * r
                        * (1. - a.abs().powi(4)),
                )
            })
            .collect::<Vec<_>>();
        p.add(Shape::line(
            pts,
            Stroke::new((r / 17.).max(1.), mix(hi, hot, 1. - t)),
        ));
    }
    p.circle_stroke(c, r, (1., mix(hi, hot, 0.6)));
}
