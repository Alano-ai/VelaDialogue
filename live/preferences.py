"""Validated, local desktop preferences. Never infer permission to retain memories."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "private"
PREFERENCES = PRIVATE / "preferences.json"
MEMORY = PRIVATE / "memory.json"
HISTORY = PRIVATE / "conversations.json"
POSITION = PRIVATE / "orb-position.json"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except RecursionError as exc:
        raise ValueError("本地数据层级过多，已保留原文件") from exc


def write_json(path, value):
    """Replace atomically in the destination directory, including non-ASCII paths."""
    body = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as f:
            name = Path(f.name)
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        name.replace(path)
    finally:
        if name is not None:
            name.unlink(missing_ok=True)


@dataclass(frozen=True)
class Preferences:
    # Device IDs are WASAPI endpoint IDs. Empty explicitly follows default devices.
    audio: str = "auto"
    microphone: str = ""
    speaker: str = ""
    recover: bool = True
    interruptions: str = "config"
    patience: str = "adaptive"
    feedback: bool = False
    anticipate: bool = True
    dynamic_tone: str = "config"
    speed: int = 100
    persona: str = ""
    private_mode: bool = False
    history_limit: int = 100
    remember: bool = False
    share_notes: bool = False
    captions: bool = False
    metrics: bool = False
    hotkey: bool = False
    topmost: bool = True
    position: bool = True
    size: int = 100
    opacity: int = 100
    color: str = "classic"
    idle_fps: int = 15
    cpu_threads: int = 6

    @classmethod
    def parse(cls, values):
        defaults = asdict(cls())
        if not isinstance(values, dict) or set(values) - set(defaults):
            raise ValueError("偏好设置含未知字段，请在设置中检查。")
        for name, v in values.items():
            if type(v) is not type(defaults[name]):
                raise ValueError(f"{name} 类型不正确")
        result = cls(**values)
        for field, options in {
            "audio": ("auto", "wasapi", "compat"),
            "interruptions": ("config", "on", "off"),
            "dynamic_tone": ("config", "on", "off"),
            "patience": ("adaptive", "patient", "quick", "standard"),
            "color": ("classic", "ocean", "sunset", "ice"),
        }.items():
            if getattr(result, field) not in options:
                raise ValueError(f"{field} 仅支持 {' / '.join(options)}")
        for field, lo, hi in (("speed", 85, 120), ("history_limit", 0, 500),
                              ("size", 60, 150), ("opacity", 40, 100),
                              ("idle_fps", 10, 24), ("cpu_threads", 1, 8)):
            if not lo <= getattr(result, field) <= hi:
                raise ValueError(f"{field} 超出范围 {lo}–{hi}")
        for field, limit in (("persona", 160), ("microphone", 1024), ("speaker", 1024)):
            text = getattr(result, field)
            if len(text) > limit or "\0" in text:
                raise ValueError(f"{field} 内容过长或含控制字符")
        if result.audio == "compat" and (result.microphone or result.speaker):
            raise ValueError("兼容模式仅使用系统默认设备，指定设备请选原生音频。")
        return result

    @classmethod
    def load(cls, path=PREFERENCES):
        return cls.parse(read_json(path, {}))

    def save(self, path=PREFERENCES):
        write_json(path, asdict(self))

    def override(self, name, default):
        choice = getattr(self, name)
        return default if choice == "config" else choice == "on"

    @property
    def keep(self):
        return 0 if self.private_mode else self.history_limit

    @property
    def notes_enabled(self):
        return self.remember and not self.private_mode

    def window(self):
        # Never send personal settings or notes over the animation channel.
        options = {k: getattr(self, k) for k in (
            "topmost", "size", "opacity", "color", "hotkey", "captions", "metrics", "idle_fps")}
        if self.position:
            try:
                point = read_json(POSITION, [])
                if isinstance(point, list) and len(point) == 2 and all(
                        type(v) is int and -100000 <= v <= 100000 for v in point):
                    options["position"] = point
            except (OSError, ValueError):
                pass
        return options
