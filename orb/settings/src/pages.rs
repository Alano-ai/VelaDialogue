use super::*;

fn source(ui: &mut Ui, label: &str, value: &mut Value, root: &str, ext: &str) {
    row(ui, label, |ui| {
        field(ui, value, "跟随默认目录", ui.available_width() - 92.);
        if button(ui, "浏览…", false).clicked() {
            if let Some(path) = dialog::browse(root, ext) {
                *value = json!(path);
            }
        }
    });
}

fn endpoint(ui: &mut Ui, label: &str, key: &str, prefs: &mut Value, devices: &[Value]) {
    row(ui, label, |ui| {
        let id = as_text(&prefs[key]);
        let shown = if id.is_empty() {
            "跟随系统默认设备"
        } else {
            devices
                .iter()
                .find(|x| x["kind"] == key && x["id"] == id)
                .map(|x| as_text(&x["name"]))
                .unwrap_or("已选设备暂时不可用")
        };
        ComboBox::from_id_salt(key)
            .width(ui.available_width())
            .selected_text(shown)
            .truncate()
            .show_ui(ui, |ui| {
                ui.selectable_value(&mut prefs[key], json!(""), "跟随系统默认设备");
                for device in devices.iter().filter(|x| x["kind"] == key) {
                    ui.selectable_value(
                        &mut prefs[key],
                        device["id"].clone(),
                        as_text(&device["name"]),
                    );
                }
            });
    });
}

impl App {
    pub(super) fn models(&mut self, ui: &mut Ui) {
        let width = (ui.available_width() - 10.) / 2.;
        let root = as_text(&self.init["root"]).to_owned();
        ui.horizontal(|ui| {
            for (id, name, subtitle) in [
                ("starter", "轻量 · CPU", "Qwen2.5  0.5B   /   MeloTTS"),
                ("qwen4", "高配 · CUDA", "Qwen4  35B-A3B   /   Serena"),
            ] {
                let chosen = self.model == self.init["presets"][id];
                let (r, resp) = ui.allocate_exact_size(vec2(width, 73.), Sense::click());
                if resp.clicked() {
                    self.model = self.init["presets"][id].clone();
                    self.ids.clear();
                }
                let col = if chosen {
                    ACCENT
                } else if resp.hovered() {
                    BLUE
                } else {
                    EDGE
                };
                let p = ui.painter();
                p.rect(
                    r,
                    13,
                    if chosen { TINT } else { CARD },
                    (1., col),
                    StrokeKind::Inside,
                );
                let top = r.left_top() + vec2(18., 21.);
                p.text(
                    top,
                    Align2::LEFT_CENTER,
                    name,
                    FontId::proportional(16.),
                    if chosen { ACCENT } else { INK },
                );
                p.text(
                    top + vec2(0., 27.),
                    Align2::LEFT_CENTER,
                    subtitle,
                    FontId::proportional(13.),
                    MUTED,
                );
                let dot = r.right_top() + vec2(-24., 22.);
                p.circle_stroke(dot, 7., (1.5, col));
                if chosen {
                    p.circle_filled(dot, 3.5, col);
                }
                resp.on_hover_cursor(CursorIcon::PointingHand);
            }
        });
        ui.add_space(4.);
        group(ui, |ui| {
            row(ui, "对话模型", |ui| {
                combo(
                    ui,
                    "chat",
                    &mut self.model["chat"],
                    &[
                        ("gguf", "GGUF · llama.cpp"),
                        ("strata", "Qwen4 · Strata"),
                        ("api", "本机 API · OpenAI 兼容"),
                    ],
                );
            });
            match as_text(&self.model["chat"]) {
                "gguf" => source(ui, "模型文件", &mut self.model["gguf"], &root, "gguf"),
                "api" => {
                    row(ui, "服务地址", |ui| {
                        if field(
                            ui,
                            &mut self.model["url"],
                            "http://127.0.0.1:11434/v1",
                            ui.available_width() - 96.,
                        )
                        .changed()
                        {
                            self.ids.clear();
                        }
                        if button(ui, "读取列表", false).clicked() {
                            self.send(json!({"action":"list","url":self.model["url"]}));
                        }
                    });
                    row(ui, "模型 ID", |ui| {
                        let w = ui.available_width() - if self.ids.is_empty() { 0. } else { 105. };
                        field(ui, &mut self.model["model"], "输入模型 ID", w);
                        if !self.ids.is_empty() {
                            ComboBox::from_id_salt("model")
                                .width(92.)
                                .selected_text("选择")
                                .show_ui(ui, |ui| {
                                    for name in &self.ids {
                                        ui.selectable_value(
                                            &mut self.model["model"],
                                            json!(name),
                                            name,
                                        );
                                    }
                                });
                        }
                    });
                    ui.label(text(
                        "只连接本机回环地址。第三方服务可能转发或保留对话。",
                        13.,
                        MUTED,
                    ));
                }
                _ => row(ui, "推理引擎", |ui| {
                    ui.label(text(
                        "Strata 0.2.34    ·    Qwen4-35B-A3B  IQ4_XS",
                        14.,
                        INK,
                    ));
                }),
            }
        });
        group(ui, |ui| {
            row(ui, "语音识别", |ui| {
                combo(
                    ui,
                    "asr",
                    &mut self.model["asr"],
                    &[("sensevoice", "SenseVoice"), ("whisper", "Whisper")],
                );
            });
            source(ui, "识别目录", &mut self.model["recognition"], &root, "");
        });
        group(ui, |ui| {
            row(ui, "语音合成", |ui| {
                combo(
                    ui,
                    "voice",
                    &mut self.model["voice"],
                    &[("vits", "VITS · CPU"), ("serena", "Qwen3-TTS · CUDA")],
                );
            });
            if self.model["voice"] == "vits" {
                source(ui, "合成文件", &mut self.model["vits"], &root, "onnx");
                row(ui, "音色编号", |ui| {
                    let mut sid = self.model["sid"].as_u64().unwrap_or(0);
                    if ui.add(DragValue::new(&mut sid).range(0..=65535)).changed() {
                        self.model["sid"] = json!(sid);
                    }
                    ui.label(text("默认音色使用 0", 13., MUTED));
                });
            } else {
                row(ui, "规模与音色", |ui| {
                    ComboBox::from_id_salt("scale")
                        .width(128.)
                        .selected_text(if self.model["size"] == "" {
                            "跟随配置"
                        } else {
                            as_text(&self.model["size"])
                        })
                        .show_ui(ui, |ui| {
                            for (key, name) in
                                [("", "跟随配置"), ("1.7B", "1.7B"), ("0.6B", "0.6B")]
                            {
                                ui.selectable_value(&mut self.model["size"], json!(key), name);
                            }
                        });
                    field(
                        ui,
                        &mut self.model["speaker"],
                        "Serena",
                        (ui.available_width() - 98.).min(150.),
                    );
                    ComboBox::from_id_salt("voice_names")
                        .width(82.)
                        .selected_text("音色")
                        .show_ui(ui, |ui| {
                            for name in [
                                "Serena", "Vivian", "Ryan", "Aiden", "Dylan", "Eric", "Ono_Anna",
                                "Sohee", "Uncle_Fu",
                            ] {
                                ui.selectable_value(&mut self.model["speaker"], json!(name), name);
                            }
                        });
                });
                source(ui, "合成目录", &mut self.model["custom_voice"], &root, "");
            }
        });
        ui.add(Label::new(text(format!("模型库    {root}"), 13., MUTED)).truncate())
            .on_hover_text(root);
    }

    pub(super) fn devices(&mut self, ui: &mut Ui) {
        let p = &mut self.prefs;
        group(ui, |ui| {
            row(ui, "音频引擎", |ui| {
                if combo(
                    ui,
                    "audio",
                    &mut p["audio"],
                    &[
                        ("auto", "自动 · 优先 WASAPI"),
                        ("wasapi", "原生 · Rust WASAPI"),
                        ("compat", "兼容 · PortAudio"),
                    ],
                ) && p["audio"] == "compat"
                {
                    p["microphone"] = json!("");
                    p["speaker"] = json!("");
                }
            });
            let devices = self.audio.as_deref().unwrap_or_default();
            ui.add_enabled_ui(p["audio"] != "compat", |ui| {
                endpoint(ui, "麦克风", "microphone", p, devices);
                endpoint(ui, "扬声器", "speaker", p, devices);
            });
            ui.add_space(4.);
            ui.label(text(
                if p["audio"] == "compat" {
                    "兼容模式使用系统默认输入和输出。"
                } else {
                    "指定设备不可用时将提示你重新选择。刷新列表不会开启麦克风。"
                },
                13.,
                MUTED,
            ));
        });
        group(ui, |ui| {
            switch(
                ui,
                "断开后自动重连",
                "仅限已接通的通话，最多尝试三次。挂断可立即取消。",
                &mut p["recover"],
            );
            rule(ui);
            row(ui, "语音打断", |ui| {
                combo(
                    ui,
                    "interruptions",
                    &mut p["interruptions"],
                    &[
                        ("config", "跟随 config.toml"),
                        ("on", "允许打断"),
                        ("off", "等回复播完再听"),
                    ],
                );
            });
        });
        group(ui, |ui| {
            ui.label(text("本机语音合成", 16., INK));
            range(ui, "CPU 线程数", &mut p["cpu_threads"], 1, 8, "");
            ui.label(text(
                "仅用于 VITS。若通话时其他程序变慢，可适当调低。",
                13.,
                MUTED,
            ));
        });
    }

    pub(super) fn conversation(&mut self, ui: &mut Ui) {
        let p = &mut self.prefs;
        group(ui, |ui| {
            row(ui, "停顿判断", |ui| {
                combo(
                    ui,
                    "patience",
                    &mut p["patience"],
                    &[
                        ("adaptive", "自适应 · 参考说话习惯"),
                        ("quick", "快速"),
                        ("standard", "标准"),
                        ("patient", "耐心 · 留出思考时间"),
                    ],
                );
            });
            range(ui, "说话速度", &mut p["speed"], 85, 120, "%");
            row(ui, "语气变化", |ui| {
                combo(
                    ui,
                    "dynamic",
                    &mut p["dynamic_tone"],
                    &[
                        ("config", "跟随 config.toml"),
                        ("on", "开启 · 仅 1.7B"),
                        ("off", "固定语气"),
                    ],
                );
            });
            rule(ui);
            switch(
                ui,
                "提前准备回复",
                "内置对话模型搭配 SenseVoice 时可减少等待，会多用一些算力。",
                &mut p["anticipate"],
            );
            rule(ui);
            switch(
                ui,
                "轻声回应",
                "允许打断时，在你明确说要想一想的长停顿里偶尔回应。",
                &mut p["feedback"],
            );
        });
        group(ui, |ui| {
            ui.label(text("交流风格", 16., INK));
            let mut value = as_text(&p["persona"]).to_string();
            ui.add(
                TextEdit::multiline(&mut value)
                    .desired_width(f32::INFINITY)
                    .desired_rows(4)
                    .char_limit(160)
                    .margin(Margin::same(12))
                    .hint_text("例如，回答简短一些。解释新概念时，先给一个日常例子。"),
            );
            ui.horizontal(|ui| {
                ui.label(text(
                    "会与对话一起提供给所选模型，请避免填写敏感信息。",
                    13.,
                    MUTED,
                ));
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                    ui.label(text(format!("{} / 160", value.chars().count()), 13., MUTED));
                });
            });
            p["persona"] = json!(value);
        });
    }
}
