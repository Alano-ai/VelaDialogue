use super::*;

fn glyph(p: &Painter, c: Pos2, key: usize, ink: Color32) {
    let at = |x: f32, y: f32| c + vec2(x, y);
    let s = Stroke::new(1.55, ink);
    let line = |pts: &[(f32, f32)]| {
        p.add(Shape::line(pts.iter().map(|&(x, y)| at(x, y)).collect(), s));
    };
    match key {
        0 => {
            for y in [-4., 1., 6.] {
                line(&[(-9., y), (0., y + 4.), (9., y)]);
                if y < 0. {
                    line(&[(-9., y), (0., y - 4.), (9., y)]);
                }
            }
        }
        1 => {
            for (i, y) in [3., 7., 4., 9., 3.].iter().enumerate() {
                let x = i as f32 * 4. - 8.;
                line(&[(x, -y), (x, *y)]);
            }
        }
        2 => {
            p.rect_stroke(
                Rect::from_center_size(at(0., -1.), vec2(18., 14.)),
                4,
                s,
                StrokeKind::Middle,
            );
            line(&[(-5., 6.), (-5., 9.), (0., 6.)]);
            for x in [-4., 0., 4.] {
                p.circle_filled(at(x, -1.), 1.1, ink);
            }
        }
        3 => {
            p.circle_stroke(c, 8.8, s);
            line(&[(-8., -1.), (-4., -3.), (4., 2.), (8., 0.)]);
        }
        4 => {
            line(&[
                (0., -9.),
                (8., -6.),
                (7., 2.),
                (5., 6.),
                (0., 9.),
                (-5., 6.),
                (-7., 2.),
                (-8., -6.),
                (0., -9.),
            ]);
            line(&[(-3., 0.), (-1., 2.), (4., -3.)]);
        }
        5 => {
            p.circle_stroke(c, 8.5, s);
            line(&[(0., -5.), (0., 1.), (4., 3.)]);
        }
        _ => {
            line(&[
                (-6., 8.),
                (-6., -8.),
                (6., -8.),
                (6., 8.),
                (0., 4.),
                (-6., 8.),
            ]);
        }
    }
}

impl App {
    pub(super) fn sidebar(&mut self, ctx: &Context) {
        SidePanel::left("rail")
            .exact_width(208.)
            .resizable(false)
            .frame(
                Frame::new()
                    .fill(RAIL)
                    .inner_margin(Margin::symmetric(14, 20)),
            )
            .show(ctx, |ui| {
                let (brand, _) = ui.allocate_exact_size(vec2(180., 52.), Sense::hover());
                let c = brand.left_center() + vec2(25., 0.);
                sphere(ui.painter(), c, 17., "classic");
                ui.painter().text(
                    c + vec2(28., 0.),
                    Align2::LEFT_CENTER,
                    "VelaDialogue",
                    FontId::proportional(18.),
                    INK,
                );
                ui.add_space(13.);
                for (i, (_, name, _)) in NAV.iter().enumerate() {
                    if i == 0 || i == 4 {
                        if i == 4 {
                            ui.add_space(10.);
                        }
                        ui.horizontal(|ui| {
                            ui.add_space(14.);
                            ui.label(text(
                                if i == 0 {
                                    "偏好设置"
                                } else {
                                    "本地数据"
                                },
                                12.,
                                MUTED,
                            ));
                        });
                        ui.add_space(2.);
                    }
                    let (r, resp) = ui.allocate_exact_size(vec2(180., 42.), Sense::click());
                    let active = i == self.page;
                    let fg = if active {
                        ACCENT
                    } else if resp.hovered() {
                        INK
                    } else {
                        MUTED
                    };
                    if active || resp.hovered() {
                        ui.painter()
                            .rect_filled(r, 9, if active { TINT } else { CARD });
                    }
                    glyph(ui.painter(), r.left_center() + vec2(25., 0.), i, fg);
                    ui.painter().text(
                        r.left_center() + vec2(49., 0.),
                        Align2::LEFT_CENTER,
                        *name,
                        FontId::proportional(15.),
                        fg,
                    );
                    if resp.clicked() && !self.busy {
                        self.page = i;
                        if !self.problem {
                            self.notice.clear();
                        }
                        self.ensure_page();
                    }
                    resp.on_hover_cursor(CursorIcon::PointingHand);
                }
                ui.with_layout(Layout::bottom_up(Align::Min), |ui| {
                    if ui.available_height() > 46. {
                        ui.horizontal(|ui| {
                            ui.add_space(13.);
                            ui.label(text(
                                concat!("VelaDialogue   v", env!("CARGO_PKG_VERSION")),
                                12.,
                                MUTED,
                            ));
                        });
                        rule(ui);
                    }
                });
            });
    }

    pub(super) fn footer(&mut self, ctx: &Context) {
        TopBottomPanel::bottom("foot").min_height(63.).frame(Frame::new().fill(BASE)
                .inner_margin(Margin::symmetric(32,14))).show(ctx,|ui| {
            ui.horizontal(|ui| {
                let hint=if !self.notice.is_empty(){self.notice.as_str()}
                    else if self.page==6 && self.notes_dirty {"记忆有未保存的修改"}
                    else if self.dirty() {"有未保存的设置"} else {"设置保存在本机"};
                ui.add_sized([(ui.available_width()-232.).max(60.),34.],
                    Label::new(text(hint,13.,if self.problem{ERROR}else{MUTED})).halign(Align::Min).truncate())
                    .on_hover_text(hint);
                ui.with_layout(Layout::right_to_left(Align::Center),|ui| {
                    if self.page==6 {
                        ui.add_enabled_ui(self.notes_dirty && !self.busy,|ui| {
                            if button(ui,"保存记忆",true).clicked() {self.save_memory();}
                        });
                    } else if self.page==5 {
                        ui.add_enabled_ui(!self.busy && self.records.as_ref().is_some_and(|v|!v.is_empty()),|ui| {
                            if button(ui,"清空记录",false).clicked(){ self.confirm=Some(Confirm::History); }
                        });
                    } else {
                        ui.add_enabled_ui(!self.busy,|ui|{
                            if button(ui,"保存设置",true).clicked() {
                                self.send(json!({"action":"save","selection":self.model,"prefs":self.prefs}));
                            }
                        });
                        ui.add_enabled_ui(self.dirty() && !self.busy,|ui|{
                            if button(ui,"撤销修改",false).clicked(){self.confirm=Some(Confirm::Revert);}
                        });
                    }
                });
            });
        });
    }

    pub(super) fn confirmation(&mut self, ctx: &Context) {
        let Some(kind) = self.confirm else {
            return;
        };
        let (title, body, verb) = match kind {
            Confirm::Exit => (
                "放弃修改并退出？",
                "尚未保存的设置或记忆会丢失。",
                "放弃并退出",
            ),
            Confirm::History => (
                "清空所有会话记录？",
                "这会永久删除本机的全部文字记录，长期记忆会保留。",
                "确认清空",
            ),
            Confirm::Revert => ("撤销本次设置修改？", "将恢复上次保存的设置。", "撤销修改"),
            Confirm::RefreshNotes => (
                "放弃未保存的记忆？",
                "将读取本机最新的记忆内容。",
                "重新读取",
            ),
        };
        Modal::new(Id::new("confirm")).show(ctx, |ui| {
            ui.set_width(376.);
            ui.label(text(title, 18., INK));
            ui.label(text(body, 14., MUTED));
            ui.add_space(12.);
            ui.horizontal(|ui| {
                if button(ui, "取消", false).clicked() {
                    self.confirm = None;
                }
                if button(ui, verb, true).clicked() {
                    self.confirm = None;
                    match kind {
                        Confirm::Exit => {
                            self.notes_dirty = false;
                            self.model = self.init["selection"].clone();
                            self.prefs = self.init["prefs"].clone();
                            ctx.send_viewport_cmd(ViewportCommand::Close);
                        }
                        Confirm::History => {
                            self.send(json!({"action":"clear_history","confirmed":true}))
                        }
                        Confirm::Revert => {
                            self.model = self.init["selection"].clone();
                            self.prefs = self.init["prefs"].clone();
                            self.notice.clear();
                        }
                        Confirm::RefreshNotes => {
                            self.notes_dirty = false;
                            self.notes = None;
                        }
                    }
                }
            });
        });
    }
}
