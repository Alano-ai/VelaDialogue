# 第三方资源与使用边界

[Apache-2.0](LICENSE) 适用于本项目自研代码。模型、预置音色、第三方应用、库与外部数据由各自的权利人提供，应分别核对实际版本的许可证、模型卡和使用限制。本仓库提供[部署清单](deploy/assets.json)与安装脚本，首次部署从上游下载所选资源。代码许可不覆盖外部权重、预置音色或运行时。仓库中用于展示界面的图标来自项目本身。

| 组件 | 用途和上游 |
| --- | --- |
| 便携环境 | [uv 0.13.15](https://github.com/astral-sh/uv/releases/tag/0.13.15) 管理 [Python](https://github.com/astral-sh/python-build-standalone) 与包环境 |
| CPU 对话 | [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) 和 [llama.cpp b13520](https://github.com/ggml-org/llama.cpp/releases/tag/b13520) |
| CPU 语音合成 | [MeloTTS](https://github.com/myshell-ai/MeloTTS) 与 [sherpa-onnx 版中文 VITS](https://huggingface.co/csukuangfj/vits-melo-tts-zh_en) |
| 识别权重 | [SenseVoice ONNX](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09)，可自备 [Whisper](https://github.com/openai/whisper) 兼容导出 |
| Silero VAD | [v6.2](https://github.com/snakers4/silero-vad/tree/v6.2) 检测语音活动 |
| SenseVoice | [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 和 [WSYue-ASR](https://huggingface.co/ASLP-lab/WSYue-ASR) 的相关说明，[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 用于识别 |
| Qwen4 | [原模型](https://huggingface.co/Qwen/Qwen4-35B-A3B) 与 [Unsloth GGUF](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) 用于生成对话 |
| Strata | [本机推理引擎](https://github.com/Niko1221/Strata) |
| Qwen3-TTS | [推理代码](https://github.com/QwenLM/Qwen3-TTS)、[1.7B CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) 及可选的 [0.6B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice) |
| 计算与声音 | [PyTorch](https://pytorch.org/)、[Transformers](https://github.com/huggingface/transformers)、[ONNX Runtime](https://github.com/microsoft/onnxruntime)、[NumPy](https://numpy.org/)、[SciPy](https://scipy.org/)、[sounddevice](https://github.com/spatialaudio/python-sounddevice)、[SoundFile](https://github.com/bastibe/python-soundfile) |
| 语音球 | [Rust](https://www.rust-lang.org/)、[wgpu](https://wgpu.rs/)、[windows-sys](https://github.com/microsoft/windows-rs)，完整依赖见 [Cargo.lock](orb/Cargo.lock) |
| 设置与音频 | [egui / eframe](https://github.com/emilk/egui)、[windows-rs](https://github.com/microsoft/windows-rs)、Windows 共享模式 WASAPI 和兼容路径 PortAudio |

Windows 版根目录的 `RUST-NOTICES.txt` 包含构建时依据锁文件汇总的 Rust 第三方声明。[打包脚本](deploy/release.py)不会将模型、开发环境和个人设置写入分发包。Python 依赖分别列在 [CPU](deploy/desktop.lock) 与 [GPU](deploy/gpu.lock) 清单。

[语音说明](docs/VOICE.md)和[本地布局](docs/SETUP.md)列出参考配置。逐轮性能数据只包含合成回放的编号、分组和耗时。另提供[精选演示](docs/DEMO.md)，使用 Qwen3-TTS CustomVoice 预置 Ryan 和 Serena 生成虚构对白。仓库不包含真人录音、私人会话、声音克隆参考或第三方试听文件。请仅使用有权用于相应用途的输入素材。
