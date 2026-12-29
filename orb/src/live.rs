//! Private stdio link to the session owner. No audio, credentials or long-term memory.
use crate::Result;
use serde_json::Value;
use std::{
    io::{self, BufRead, Write},
    sync::{Arc, Mutex},
    thread,
};

#[derive(Default, Clone, Copy, Debug, PartialEq)]
pub struct State {
    pub mode: usize,
    pub energy: f32,
    pub mic: bool,
    pub recovering: bool,
}

impl State {
    pub fn loading() -> Self {
        Self {
            mode: 4,
            ..Self::default()
        }
    }

    fn parse(line: &str) -> Option<Self> {
        let (name, value) = line.split_once(' ')?;
        let (mode, mic) = match name {
            "idle" => (0, false),
            "listen" => (1, true),
            "think" => (2, true),
            "speak" => (3, true),
            "loading" | "recover" => (4, false),
            "error" => (5, false),
            "error-open" => (5, true),
            _ => return None,
        };
        let level = value.parse::<u16>().ok()?;
        if level > 1000 {
            return None;
        }
        let energy = if mode == 1 || mode == 3 {
            f32::from(level) / 1000.
        } else {
            0.
        };
        Some(Self {
            mode,
            energy,
            mic,
            recovering: name == "recover",
        })
    }

    pub fn click(self) -> Option<&'static str> {
        if self.mic || self.recovering {
            Some("hangup")
        } else if self.mode == 0 {
            Some("start")
        } else {
            None
        }
    }
}

#[derive(Clone, Debug)]
pub struct Config {
    pub size: i32,
    pub opacity: f32,
    pub topmost: bool,
    pub color: usize,
    pub position: Option<(i32, i32)>,
    pub hotkey: bool,
    pub captions: bool,
    pub metrics: bool,
    pub idle_fps: u32,
}

impl Config {
    pub fn parse(v: &Value) -> Self {
        let num = |k: &str, default: i64, lo, hi| v[k].as_i64().unwrap_or(default).clamp(lo, hi);
        let flag = |k: &str| v[k].as_bool().unwrap_or(false);
        let position = v["position"].as_array().and_then(|a| {
            if a.len() != 2 {
                return None;
            }
            let x = a[0].as_i64()?;
            let y = a[1].as_i64()?;
            if !(-100000..=100000).contains(&x) || !(-100000..=100000).contains(&y) {
                return None;
            }
            Some((x as i32, y as i32))
        });
        Self {
            size: num("size", 100, 60, 150) as i32,
            opacity: num("opacity", 100, 40, 100) as f32 / 100.,
            topmost: v["topmost"].as_bool().unwrap_or(true),
            color: match v["color"].as_str() {
                Some("ocean") => 1,
                Some("sunset") => 2,
                Some("ice") => 3,
                _ => 0,
            },
            position,
            hotkey: flag("hotkey"),
            captions: flag("captions"),
            metrics: flag("metrics"),
            idle_fps: num("idle_fps", 15, 10, 24) as u32,
        }
    }
}

enum Update {
    State(State),
    Config(Config),
    Panel(Value),
}
impl Update {
    fn read(line: &str) -> Option<Self> {
        if line.len() > 16384 {
            return None;
        }
        if let Some(v) = line.strip_prefix("config ") {
            return Some(Self::Config(Config::parse(&serde_json::from_str(v).ok()?)));
        }
        if let Some(v) = line.strip_prefix("panel ") {
            return serde_json::from_str(v).ok().map(Self::Panel);
        }
        State::parse(line).map(Self::State)
    }
}

// State, settings and overlays are snapshots. A menu or a stalled GPU must
// never fill the owner's pipe or enqueue seconds of obsolete microphone levels.
#[derive(Default)]
struct Inbox {
    state: Option<State>,
    config: Option<Config>,
    panel: Option<Value>,
    closed: bool,
}

impl Inbox {
    fn push(&mut self, update: Update) {
        match update {
            Update::State(v) => self.state = Some(v),
            Update::Config(v) => self.config = Some(v),
            Update::Panel(v) => self.panel = Some(v),
        }
    }
}

pub struct Link {
    inbox: Arc<Mutex<Inbox>>,
    pub state: State,
    pub config: Config,
    pub changed: bool,
    pub panel: Value,
}

impl Link {
    pub fn connect() -> Result<Self> {
        let inbox = Arc::new(Mutex::new(Inbox::default()));
        let receiver = inbox.clone();
        thread::Builder::new()
            .name("voice-state".into())
            .spawn(move || {
                for line in io::stdin().lock().lines() {
                    let Some(state) = line.ok().and_then(|s| Update::read(&s)) else {
                        break;
                    };
                    receiver.lock().unwrap().push(state);
                }
                receiver.lock().unwrap().closed = true;
            })?;
        Self::send("opened")?;
        Ok(Self {
            inbox,
            state: State::loading(),
            config: Config::parse(&Value::Null),
            changed: false,
            panel: Value::Null,
        })
    }

    pub fn send(command: &str) -> io::Result<()> {
        let mut output = io::stdout().lock();
        writeln!(output, "{command}")?;
        output.flush()
    }

    // EOF means the session owner exited, including abnormal shutdown.
    pub fn update(&mut self) -> bool {
        let mut latest = self.inbox.lock().unwrap();
        if let Some(state) = latest.state.take() {
            self.state = state;
        }
        self.changed = latest.config.is_some();
        if let Some(config) = latest.config.take() {
            self.config = config;
        }
        if let Some(panel) = latest.panel.take() {
            self.panel = panel;
        }
        !latest.closed
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn coalescing_preserves_configuration_and_last_device_state() {
        let mut inbox = Inbox::default();
        inbox.push(Update::read(r#"config {"captions":true,"size":90}"#).unwrap());
        for _ in 0..10000 {
            inbox.push(Update::read("speak 800").unwrap());
        }
        inbox.push(Update::read(r#"panel {"caption":"新字幕"}"#).unwrap());
        inbox.push(Update::read("idle 0").unwrap());
        let mut link = Link {
            inbox: Arc::new(Mutex::new(inbox)),
            config: Config::parse(&Value::Null),
            state: State::loading(),
            panel: Value::Null,
            changed: false,
        };
        assert!(link.update());
        assert_eq!(link.state.click(), Some("start"));
        assert!(link.changed && link.config.captions);
        assert_eq!(link.config.size, 90);
        assert_eq!(link.panel["caption"], "新字幕");
        assert!(link.update());
        assert!(!link.changed);
        link.inbox.lock().unwrap().closed = true;
        assert!(!link.update());
    }

    #[test]
    fn controls_follow_confirmed_device_state() {
        assert_eq!(State::parse("recover 0").unwrap().click(), Some("hangup"));
        assert!(!State::parse("recover 0").unwrap().mic);
        assert_eq!(State::loading().click(), None);
        assert_eq!(State::parse("idle 0").unwrap().click(), Some("start"));
        for name in ["listen", "speak", "think", "error-open"] {
            assert_eq!(
                State::parse(&format!("{name} 500")).unwrap().click(),
                Some("hangup")
            );
        }
        assert_eq!(State::parse("error 0").unwrap().click(), None);
        assert_eq!(State::parse("listen 500").unwrap().energy, 0.5);
        assert_eq!(State::parse("think 500").unwrap().energy, 0.);
        for invalid in ["start", "idle 1001", "listen NaN", "speak 5 foo"] {
            assert!(State::parse(invalid).is_none());
        }
    }
}
