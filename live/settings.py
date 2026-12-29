"""Local model selection. Paths in a selection are relative to the shared library."""
import json
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
SELECTION = ROOT / "private/model-selection.json"
LLAMA = TOOLS / "llama-b13520/llama-server.exe"
STRATA = TOOLS / "strata-0.2.34"
PREPARED = Path("strata-engine/Qwen4-35B-A3B-UD-IQ4_XS-0.1.84")
TRUNK = "trunk40-UD-IQ4_XS.gguf"
PROFILE = "expert-profile-40x256.bin"
ASR_DIR = "sherpa-onnx/sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
MELO = "csukuangfj/vits-melo-tts-zh_en/model.onnx"
SMALL = "Qwen/Qwen2.5-0.5B-Instruct-GGUF/qwen2.5-0.5b-instruct-q4_k_m.gguf"


def library():
    if os.getenv("VELA_MODELS"):
        return Path(os.environ["VELA_MODELS"]).expanduser().resolve()
    if Path("E:/Models/models.json").is_file():
        return Path("E:/Models")
    return Path.home() / ".cache/VelaDialogue/models"


def resolve(name):
    return library() / Path(name).expanduser()


def endpoint(url):
    parts = urlsplit(url)
    if (parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost", "::1")
            or parts.username is not None or parts.query or parts.fragment or not parts.port
            or not re.fullmatch(r"(/[A-Za-z0-9._~-]+)*/?", parts.path)):
        raise ValueError("请填写本机地址和端口，例如 http://127.0.0.1:11434/v1")
    host = "::1" if parts.hostname == "::1" else "127.0.0.1"
    return host, parts.port, parts.path.rstrip("/") or "/v1"


def preset(name):
    if name not in ("starter", "qwen4"):
        raise ValueError("VELA_PROFILE 应为 starter 或 qwen4")
    lite = name == "starter"
    return dict(chat="gguf" if lite else "strata", gguf=SMALL,
                url="http://127.0.0.1:11434/v1", model="",
                asr="sensevoice", recognition=ASR_DIR,
                voice="vits" if lite else "serena", vits=MELO, speaker="Serena",
                custom_voice="", sid=0, size="")


def validate(s):
    if not isinstance(s, dict) or set(s) != set(preset("starter")):
        raise ValueError("模型选择格式错误，请使用 Models.cmd 重新选择")
    if any(not isinstance(v, str) for k, v in s.items() if k != "sid"):
        raise ValueError("模型配置需要使用字符串")
    if (s["chat"] not in ("gguf", "api", "strata") or s["asr"] not in ("sensevoice", "whisper")
            or s["voice"] not in ("vits", "serena") or s["size"] not in ("", "1.7B", "0.6B")
            or type(s["sid"]) is not int or s["sid"] < 0):
        raise ValueError("不支持的模型类型、规模或音色编号")
    if s["chat"] == "api":
        endpoint(s["url"])
        if not s["model"].strip():
            raise ValueError("请选择或填写本机服务的模型 ID")
    if s["chat"] == "gguf" and not s["gguf"].lower().endswith(".gguf"):
        raise ValueError("请选择 GGUF 文件")
    if not s["recognition"] or not (s["speaker"] if s["voice"] == "serena" else s["vits"]):
        raise ValueError("请检查语音模型或音色")
    return s


def selected(path=SELECTION, *, environment=True):
    if environment and os.getenv("VELA_PROFILE"):
        return preset(os.environ["VELA_PROFILE"])
    if path.exists():
        return validate(json.loads(path.read_text(encoding="utf-8-sig")))
    return preset("qwen4")


def save(s, path=SELECTION):
    validate(s)
    from preferences import write_json
    write_json(path, s)


def voice_dir(s):
    try:
        voice = tomllib.loads((ROOT/"config.toml").read_text(encoding="utf-8-sig")).get("voice", {})
    except FileNotFoundError:
        voice = {}
    if not isinstance(voice, dict):
        raise ValueError("config.toml 的 voice 需要为表")
    size = s["size"] or voice.get("tts_size", "1.7B")
    return resolve(s["custom_voice"] or f"Qwen/Qwen3-TTS-12Hz-{size}-CustomVoice")


def asr_dir(s):
    folder = resolve(s["recognition"])
    legacy = TOOLS / "models" / ("sherpa-onnx-" + Path(ASR_DIR).name)
    if s["recognition"] == ASR_DIR and not folder.exists() and legacy.exists():
        return legacy
    return folder


def vad_dir():
    path = library() / "snakers4"
    if not (path/"silero-vad-v6.2/silero_vad.onnx").exists() and (TOOLS/"models").exists():
        return TOOLS / "models"
    return path


def speech_files(s):
    folder = asr_dir(s)
    yield folder / "tokens.txt"
    if s["asr"] == "whisper":
        yield folder / "encoder.onnx"
        yield folder / "decoder.onnx"
    else:
        yield folder / "model.int8.onnx"
    if s["voice"] == "vits":
        model = resolve(s["vits"])
        yield model
        yield model.parent / "tokens.txt"
        yield model.parent / "lexicon.txt"
    else:
        folder = voice_dir(s)
        for name in ("config.json", "model.safetensors", "vocab.json", "merges.txt",
                     "tokenizer_config.json", "preprocessor_config.json", "generation_config.json",
                     "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors",
                     "speech_tokenizer/preprocessor_config.json"):
            yield folder / name
    yield vad_dir() / "silero-vad-v6.2/silero_vad.onnx"


def required(s):
    yield from speech_files(s)
    if s["chat"] == "gguf":
        yield LLAMA
        yield resolve(s["gguf"])
    elif s["chat"] == "strata":
        from local_chat import strata_port
        if not strata_port():
            yield STRATA / "control/python/python.exe"
            yield STRATA / "q4engine/strata.exe"
            yield library() / "unsloth/Qwen4-35B-A3B-GGUF/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf"
            for file in (TRUNK, PROFILE, "pack/index.txt", "pack/native_experts.txt", "pack/dense.bin", "pack/tokenizer/vocab.json"):
                yield library() / PREPARED / file


def missing(s):
    return [str(p) for p in required(s) if not p.is_file() or not p.stat().st_size]
