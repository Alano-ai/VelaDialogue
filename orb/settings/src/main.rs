#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
//! Windows settings. Bidirectional UTF-8 IPC with the local model manager.
mod dialog;
mod nav;
mod pages;
mod personal;
#[cfg(feature = "preview")]
mod preview;
mod theme;

use eframe::egui::*;
use serde_json::{json, Value};
use std::{
    io::{self, BufRead, Write},
    sync::mpsc::{self, Receiver},
    thread,
};
use theme::*;

const TITLE: &str = "VelaDialogue · 设置";
const NAV: [(&str, &str, &str); 7] = [
    ("models", "本机模型", "选择对话、识别和合成模型"),
    ("audio", "音频设备", "选择通话使用的麦克风与扬声器"),
    ("conversation", "对话方式", "调整语速、停顿和说话风格"),
    ("appearance", "语音球", "调整悬浮窗口、字幕和快捷键"),
    ("privacy", "隐私与记录", "控制设备上的对话记录和长期记忆"),
    ("history", "会话历史", "查看本机保存的文字记录"),
    ("memory", "长期记忆", "管理你明确要求记住的内容"),
];

fn main() -> eframe::Result {
    let (tx, rx) = mpsc::channel();
    let (wake, ui) = mpsc::channel::<Context>();
    thread::spawn(move || {
        let mut ctx = None;
        for line in io::stdin().lock().lines() {
            let Ok(body) = line else { break };
            let Ok(message) = serde_json::from_str(&body) else {
                break;
            };
            if tx.send(message).is_err() {
                return;
            }
            if ctx.is_none() {
                ctx = ui.recv().ok();
            }
            if let Some(ctx) = ctx.as_ref() {
                ctx.request_repaint();
            }
        }
        if let Some(ctx) = ctx {
            let _ = tx.send(Value::Null);
            ctx.request_repaint();
        }
    });
    let Ok(init) = rx.recv() else { return Ok(()) };
    if init["kind"] != "init" {
        return Ok(());
    }
    let options = eframe::NativeOptions {
        viewport: ViewportBuilder::default()
            .with_title(TITLE)
            .with_inner_size([1000., 744.])
            .with_min_inner_size([816., 560.])
            .with_icon(icon()),
        centered: true,
        persist_window: false,
        renderer: eframe::Renderer::Wgpu,
        ..Default::default()
    };
    eframe::run_native(
        TITLE,
        options,
        Box::new(move |cc| {
            theme::install(&cc.egui_ctx);
            let _ = wake.send(cc.egui_ctx.clone());
            Ok(Box::new(App::new(init, rx)))
        }),
    )
}

#[derive(PartialEq, Clone, Copy)]
enum Confirm {
    Exit,
    History,
    Revert,
    RefreshNotes,
}

struct App {
    init: Value,
    rx: Receiver<Value>,
    model: Value,
    prefs: Value,
    page: usize,
    busy: bool,
    notice: String,
    problem: bool,
    confirm: Option<Confirm>,
    audio: Option<Vec<Value>>,
    ids: Vec<String>,
    records: Option<Vec<Value>>,
    notes: Option<Vec<(String, String)>>,
    notes_dirty: bool,
    search: String,
    #[cfg(feature = "preview")]
    preview: preview::Preview,
}

impl App {
    fn new(init: Value, rx: Receiver<Value>) -> Self {
        let page = NAV
            .iter()
            .position(|(key, _, _)| init["section"] == *key)
            .unwrap_or_default();
        let mut app = Self {
            model: init["selection"].clone(),
            prefs: init["prefs"].clone(),
            page,
            busy: false,
            notice: as_text(&init["notice"]).into(),
            problem: false,
            confirm: None,
            audio: None,
            ids: vec![],
            records: None,
            notes: None,
            notes_dirty: false,
            search: String::new(),
            rx,
            init,
            #[cfg(feature = "preview")]
            preview: preview::Preview::default(),
        };
        app.ensure_page();
        app
    }

    fn dirty(&self) -> bool {
        self.model != self.init["selection"] || self.prefs != self.init["prefs"]
    }

    fn ensure_page(&mut self) {
        if self.busy {
            return;
        }
        match self.page {
            1 if self.audio.is_none() => {
                self.audio = Some(vec![]);
                self.send(json!({"action":"devices"}));
            }
            5 if self.records.is_none() => {
                self.records = Some(vec![]);
                self.send(json!({"action":"history"}));
            }
            6 if self.notes.is_none() => {
                self.notes = Some(vec![]);
                self.send(json!({"action":"memory"}));
            }
            _ => {}
        }
    }

    fn send(&mut self, body: Value) {
        if self.busy {
            return;
        }
        let mut pipe = io::stdout().lock();
        self.busy = writeln!(pipe, "{body}").and_then(|_| pipe.flush()).is_ok();
        self.problem = !self.busy;
        self.notice = if self.busy {
            "正在处理…"
        } else {
            "设置服务已退出"
        }
        .into();
    }

    fn receive(&mut self, response: Value) {
        self.busy = false;
        self.problem = response["kind"] == "error";
        self.notice = as_text(&response[if self.problem { "message" } else { "info" }]).to_string();
        match as_text(&response["kind"]) {
            "saved" => {
                self.init["selection"] = self.model.clone();
                self.init["prefs"] = self.prefs.clone();
            }
            "list" => {
                self.ids = response["models"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(Value::as_str)
                    .map(str::to_owned)
                    .collect();
                if let Some(first) = self.ids.first() {
                    if !self.ids.iter().any(|v| v == as_text(&self.model["model"])) {
                        self.model["model"] = json!(first);
                    }
                }
            }
            "devices" => self.audio = response["devices"].as_array().cloned(),
            "history" => self.records = response["rows"].as_array().cloned(),
            "memory" => {
                self.notes = Some(
                    response["notes"]
                        .as_object()
                        .into_iter()
                        .flatten()
                        .map(|(k, v)| (k.to_owned(), as_text(v).to_owned()))
                        .collect(),
                );
                self.notes_dirty = false;
            }
            _ => {}
        }
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &Context, _: &mut eframe::Frame) {
        while let Ok(msg) = self.rx.try_recv() {
            if msg.is_null() {
                self.confirm = None;
                self.init["selection"] = self.model.clone();
                self.init["prefs"] = self.prefs.clone();
                self.notes_dirty = false;
                ctx.send_viewport_cmd(ViewportCommand::Close);
                return;
            }
            self.receive(msg);
        }
        if ctx.input(|i| i.viewport().close_requested()) && (self.dirty() || self.notes_dirty) {
            ctx.send_viewport_cmd(ViewportCommand::CancelClose);
            self.confirm = Some(Confirm::Exit);
        }
        self.ensure_page();
        self.sidebar(ctx);
        self.footer(ctx);
        CentralPanel::default()
            .frame(
                Frame::new()
                    .fill(BASE)
                    .inner_margin(Margin::symmetric(32, 22)),
            )
            .show(ctx, |ui| {
                let (_, title, subtitle) = NAV[self.page];
                ui.horizontal(|ui| {
                    ui.vertical(|ui| {
                        ui.label(text(title, 26., INK).strong());
                        ui.label(text(subtitle, 14., MUTED));
                    });
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if self.page == 0 && button(ui, "检查文件", false).clicked() && !self.busy
                        {
                            self.send(json!({"action":"check","selection":self.model}));
                        } else if (self.page == 1 || self.page >= 5)
                            && button(ui, "刷新", false).clicked()
                            && !self.busy
                        {
                            match self.page {
                                1 => self.audio = None,
                                5 => self.records = None,
                                6 if self.notes_dirty => self.confirm = Some(Confirm::RefreshNotes),
                                6 => self.notes = None,
                                _ => {}
                            }
                            self.ensure_page();
                        }
                    });
                });
                ui.add_space(17.);
                ui.add_enabled_ui(!self.busy, |ui| {
                    ScrollArea::vertical()
                        .id_salt(("scroll", self.page))
                        .auto_shrink([false, false])
                        .show(ui, |ui| {
                            ui.set_width(ui.available_width() - 4.);
                            match self.page {
                                0 => self.models(ui),
                                1 => self.devices(ui),
                                2 => self.conversation(ui),
                                3 => self.appearance(ui),
                                4 => self.privacy(ui),
                                5 => self.history(ui),
                                6 => self.memory(ui),
                                _ => {}
                            }
                            ui.add_space(8.);
                        });
                });
            });
        self.confirmation(ctx);
        #[cfg(feature = "preview")]
        preview::update(self, ctx);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn instance(section: &str) -> App {
        let (_, rx) = mpsc::channel();
        App::new(
            json!({
                "kind": "init", "section": section,
                "selection": {"model":"local", "chat":"api"},
                "prefs": {"history_limit":100, "remember":false}
            }),
            rx,
        )
    }

    #[test]
    fn open_only_requested_data_pages() {
        for (section, expected) in [("appearance", 3), ("unknown", 0), ("privacy", 4)] {
            let app = instance(section);
            assert_eq!(app.page, expected);
            assert!(app.notes.is_none() && app.records.is_none() && app.audio.is_none());
            assert!(!app.busy && !app.dirty());
        }
    }

    #[test]
    fn failed_save_preserves_edits_until_confirmed() {
        let mut app = instance("models");
        app.prefs["history_limit"] = json!(30);
        app.busy = true;
        app.receive(json!({"kind":"error","message":"测试失败"}));
        assert!(!app.busy && app.problem && app.dirty());
        assert_eq!(app.notice, "测试失败");
        assert_eq!(app.init["prefs"]["history_limit"], 100);
        app.receive(json!({"kind":"saved","info":"已保存"}));
        assert!(!app.dirty() && !app.problem);
        assert_eq!(app.init["prefs"]["history_limit"], 30);
    }

    #[test]
    fn refreshing_available_models_keeps_selected_id() {
        let mut app = instance("models");
        app.receive(json!({"kind":"list","models":["other","local"]}));
        assert_eq!(app.model["model"], "local");
        assert!(!app.dirty());
        app.receive(json!({"kind":"list","models":["other"]}));
        assert!(app.dirty());
        assert_eq!(app.model["model"], "other");
        app.receive(json!({"kind":"list","models":[]}));
        assert_eq!(app.model["model"], "other");
    }

    #[test]
    fn notes_have_a_separate_save_and_duplicate_check() {
        let mut app = instance("privacy");
        app.notes = Some(vec![
            ("偏好".into(), "咖啡".into()),
            (" 偏好".into(), "茶".into()),
        ]);
        app.notes_dirty = true;
        app.save_memory();
        assert!(app.problem && app.notes_dirty && !app.busy);
        assert_eq!(app.notes.as_ref().unwrap().len(), 2);
        app.prefs["remember"] = json!(true);
        app.receive(json!({"kind":"memory","notes":{"偏好":"茶"}}));
        assert!(!app.notes_dirty && app.dirty());
        assert_eq!(app.notes.unwrap(), [("偏好".to_owned(), "茶".to_owned())]);
    }
}
