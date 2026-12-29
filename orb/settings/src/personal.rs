use super::*;
impl App {
    pub(super) fn appearance(&mut self, ui: &mut Ui) {
        let p = &mut self.prefs;
        group(ui, |ui| {
            ui.horizontal(|ui| {
                let (r, _) = ui.allocate_exact_size(vec2(139., 138.), Sense::hover());
                let size = p["size"].as_f64().unwrap_or(100.) as f32;
                sphere(
                    ui.painter(),
                    r.center(),
                    42. * (size / 100.).sqrt(),
                    as_text(&p["color"]),
                );
                ui.vertical(|ui| {
                    ui.horizontal(|ui| {
                        for (k, t) in [
                            ("classic", "极光"),
                            ("ocean", "深海"),
                            ("sunset", "日落"),
                            ("ice", "冰蓝"),
                        ] {
                            ui.selectable_value(&mut p["color"], json!(k), t);
                        }
                    });
                    range(ui, "窗口大小", &mut p["size"], 60, 150, "%");
                    range(ui, "不透明度", &mut p["opacity"], 40, 100, "%");
                });
            });
        });
        group(ui, |ui| {
            switch(ui, "始终置顶", "", &mut p["topmost"]);
            switch(ui, "记住窗口位置", "", &mut p["position"]);
            range(ui, "待机帧率", &mut p["idle_fps"], 10, 24, " FPS");
            rule(ui);
            switch(
                ui,
                "全局通话快捷键",
                "Ctrl + Alt + V 接通或挂断，语音球退出时释放。",
                &mut p["hotkey"],
            );
        });
        group(ui, |ui| {
            switch(
                ui,
                "实时字幕",
                "显示已确认的话语和播完的回复，挂断后立即清空。",
                &mut p["captions"],
            );
            rule(ui);
            switch(
                ui,
                "性能数据",
                "显示识别、生成、合成耗时和设备可用的性能指标。",
                &mut p["metrics"],
            );
        });
    }

    pub(super) fn privacy(&mut self, ui: &mut Ui) {
        let p = &mut self.prefs;
        group(ui, |ui| {
            switch(
                ui,
                "无记录模式",
                "不保存新对话，不读写长期记忆。已保存的内容保持不变。",
                &mut p["private_mode"],
            );
            rule(ui);
            ui.add_enabled_ui(p["private_mode"] != true, |ui| {
                range(ui, "记录上限", &mut p["history_limit"], 0, 500, " 轮");
                ui.label(text(
                    "设为 0 可关闭新记录。下次写入时按上限保留最近的文字。",
                    13.,
                    MUTED,
                ));
            });
        });
        group(ui, |ui| {
            ui.add_enabled_ui(p["private_mode"] != true, |ui| {
                switch(
                    ui,
                    "使用长期记忆",
                    "开启后，明确说“记住我叫小林”或“忘记我的名字”可更新记忆。",
                    &mut p["remember"],
                );
                rule(ui);
                ui.add_enabled_ui(p["remember"] == true, |ui| {
                    switch(
                        ui,
                        "允许向外部本机服务提供记忆",
                        "仅影响自选 API 和自行运行的 Strata，默认关闭。",
                        &mut p["share_notes"],
                    );
                });
            });
        });
        group(ui, |ui| {
            ui.label(text("数据存放位置", 16., INK));
            ui.label(text("会话与记忆分别保存在项目 private 目录下的 conversations.json 和 memory.json。文件为本地明文，可以在左侧对应页面查看和管理。",14.,MUTED));
            ui.label(text("通话音频不写入文件。本次通话的上下文在挂断时清空。外部本机服务有自己的日志和数据处理设置。",14.,MUTED));
        });
    }

    pub(super) fn history(&mut self, ui: &mut Ui) {
        let records = self.records.as_deref().unwrap_or_default();
        ui.horizontal(|ui| {
            ui.add(
                TextEdit::singleline(&mut self.search)
                    .margin(Margin::symmetric(12, 8))
                    .hint_text("搜索问题或回复")
                    .desired_width(ui.available_width() - 130.),
            );
            ui.label(text(format!("共 {} 轮", records.len()), 13., MUTED));
        });
        ui.add_space(7.);
        let query = self.search.trim().to_lowercase();
        let mut visible = 0;
        for (index, row) in records.iter().enumerate() {
            let q = as_text(&row["user"]);
            let reply = as_text(&row["assistant"]);
            if !query.is_empty()
                && !q.to_lowercase().contains(&query)
                && !reply.to_lowercase().contains(&query)
            {
                continue;
            }
            visible += 1;
            ui.push_id(index, |ui| {
                group(ui, |ui| {
                    ui.horizontal(|ui| {
                        let date = as_text(&row["time"])
                            .chars()
                            .take(19)
                            .collect::<String>()
                            .replace('T', "  ");
                        ui.label(text(date, 13., MUTED));
                        let status = match as_text(&row["status"]) {
                            "interrupted" => "已打断",
                            "failed" => "未完成",
                            _ => "",
                        };
                        if !status.is_empty() {
                            ui.label(text(status, 13., BLUE));
                        }
                    });
                    ui.label(text(format!("你      {q}"), 15., INK));
                    ui.label(text(
                        format!(
                            "Vela   {}",
                            if reply.is_empty() {
                                "未播完可记录的内容"
                            } else {
                                reply
                            }
                        ),
                        15.,
                        ACCENT,
                    ));
                })
            });
        }
        if visible == 0 && !self.busy {
            blank(
                ui,
                if query.is_empty() {
                    "还没有会话记录"
                } else {
                    "没有找到匹配的记录"
                },
                "只显示保存在本机的文字，不包含录音。",
            );
        }
    }

    pub(super) fn memory(&mut self, ui: &mut Ui) {
        ui.label(text(
            "每条记忆都有一个唯一名称。最多 32 条，修改后请保存。",
            14.,
            MUTED,
        ));
        ui.add_space(4.);
        let notes = self.notes.get_or_insert_with(Vec::new);
        let mut remove = None;
        for (i, (key, value)) in notes.iter_mut().enumerate() {
            ui.push_id(i, |ui| {
                group(ui, |ui| {
                    ui.horizontal(|ui| {
                        self.notes_dirty |= ui
                            .add(
                                TextEdit::singleline(key)
                                    .desired_width(108.)
                                    .margin(Margin::same(7))
                                    .char_limit(18)
                                    .hint_text("名称"),
                            )
                            .changed();
                        self.notes_dirty |= ui
                            .add(
                                TextEdit::singleline(value)
                                    .desired_width(ui.available_width() - 117.)
                                    .margin(Margin::same(7))
                                    .char_limit(100)
                                    .hint_text("记忆内容"),
                            )
                            .changed();
                        if button(ui, "移除", false).clicked() {
                            remove = Some(i);
                        }
                    });
                })
            });
        }
        if let Some(i) = remove {
            notes.remove(i);
            self.notes_dirty = true;
        }
        if notes.is_empty() && !self.busy {
            blank(
                ui,
                "没有长期记忆",
                "可以手动添加，也可以在隐私设置中开启语音记忆。",
            );
        }
        ui.add_enabled_ui(notes.len() < 32, |ui| {
            if button(ui, "＋  添加记忆", false).clicked() {
                notes.push((String::new(), String::new()));
                self.notes_dirty = true;
            }
        });
    }

    pub(super) fn save_memory(&mut self) {
        let mut table = serde_json::Map::new();
        for (k, v) in self.notes.iter().flatten() {
            if k.trim().is_empty() || v.trim().is_empty() || table.contains_key(k.trim()) {
                self.notice = "请检查空白或重复的记忆名称，内容不能为空。".into();
                self.problem = true;
                return;
            }
            table.insert(k.trim().to_owned(), json!(v.trim()));
        }
        self.send(json!({"action":"save_memory","notes":table}));
    }
}

fn blank(ui: &mut Ui, headline: &str, explanation: &str) {
    ui.vertical_centered(|ui| {
        ui.add_space(58.);
        let (r, _) = ui.allocate_exact_size(vec2(104., 112.), Sense::hover());
        sphere(ui.painter(), r.center(), 35., "ocean");
        ui.label(text(headline, 19., INK));
        ui.label(text(explanation, 14., MUTED));
        ui.add_space(35.);
    });
}
