# 第三方资源与使用边界

[Apache-2.0](LICENSE) 适用于本项目自研代码。模型、预置音色、第三方应用、库与外部数据由各自的权利人提供，应分别核对实际版本的许可证、模型卡和使用限制。此仓库不分发这些资源。仓库中用于展示界面的图标来自项目本身。

| 组件 | 用途和上游 |
| --- | --- |
| Silero VAD | [v6.2](https://github.com/snakers4/silero-vad/tree/v6.2) 检测语音活动 |
| SenseVoice | [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 和 [WSYue-ASR](https://huggingface.co/ASLP-lab/WSYue-ASR) 的相关说明，[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 用于识别 |
| Qwen4 | [原模型](https://huggingface.co/Qwen/Qwen4-35B-A3B) 与 [Unsloth GGUF](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) 用于生成对话 |
| Strata | [本机推理引擎](https://github.com/Niko1221/Strata) |
| Qwen3-TTS | [推理代码](https://github.com/QwenLM/Qwen3-TTS)、[1.7B CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) 及可选的 [0.6B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice) |
| 计算与声音 | [PyTorch](https://pytorch.org/)、[Transformers](https://github.com/huggingface/transformers)、[ONNX Runtime](https://github.com/microsoft/onnxruntime)、[NumPy](https://numpy.org/)、[SciPy](https://scipy.org/)、[sounddevice](https://github.com/spatialaudio/python-sounddevice)、[SoundFile](https://github.com/bastibe/python-soundfile) |
| 桌面界面 | [Qt for Python / PySide6](https://doc.qt.io/qtforpython-6/) |

[版本记录](docs/VOICE.md)和[本地布局](docs/SETUP.md)列出参考配置。公开的测试数据只包含合成回放的编号、分组和耗时。仓库未附带可供克隆的参考语音、个人对话或第三方试听文件。请仅使用有权用于相应用途的输入素材。
