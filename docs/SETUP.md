# 运行与验证

<a id="tests"></a>
## 1 · 不下载模型也能做的验证

复算已发布的测量数据只需 Python 3.11。在仓库根目录运行 `python benchmarks/summarize.py`，会输出前后两版的 P50、P95 和提前提交计数。[数据说明](../benchmarks/README.md)列出了分组及计算方法。

在 Windows x64 的 PowerShell 中使用 Python 3.11 创建独立测试环境。下列命令只为当前仓库创建虚拟环境并安装测试依赖。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -B -X utf8 live/test_voice.py
```

测试使用离屏 Qt 窗口、内存中的声音帧和模拟的模型响应。不会下载模型、开启麦克风或启动真实的推理服务。运行测试无需配置下文的目录。

<a id="runtime"></a>
## 2 · 完整语音实验的参考环境

完整推理路径在 Windows x64、RTX 3090 24 GiB 上验证。该配置描述实验环境，不能据此推断最低配置。启动脚本不会安装依赖。请先核对[第三方来源](../THIRD_PARTY.md)。所有路径都相对仓库根目录，表中盘符路径除外。

| 位置 | 原实验机内容 |
| --- | --- |
| `.tools/runtime/cpython-3.11-windows-x86_64-none/` | Windows Python 3.11，含 python.exe 和 pythonw.exe |
| `.tools/ui/` | PySide6 Essentials 与 Shiboken 6.12.1 |
| `.tools/site-packages/` | NumPy 2.3.5、SciPy 1.17.1、sounddevice 0.5.6、soundfile 0.14.0、sherpa-onnx 2.0.4、onnxruntime-directml 1.24.4。Silero 使用 CPU provider |
| `.tools/cuda-lib/` | PyTorch 2.10.0+cu128 及配套音频和 CUDA 依赖 |
| `.tools/qwen-voice/` | qwen-tts 0.1.1、Transformers 4.57.3 及配套依赖 |
| `.tools/models/silero-vad-v6.2/silero_vad.onnx` | Silero 模型，启动时核对 SHA-256 |
| `.tools/models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/` | SenseVoice 的 model.int8.onnx 与 tokens.txt |
| `E:/Models/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice/` | 默认 Serena 完整模型目录 |
| `.tools/strata-0.2.34/` | Control 子目录 control 与引擎 q4engine/strata.exe |
| `E:/Models/unsloth/` 和 `E:/Models/strata-engine/` | [Qwen4 文件清单](QWEN4.md)中的两片 GGUF、转换后的主干、专家配置和推理包 |

路径处理见 [local_env.py](../live/local_env.py)、[local_chat.py](../live/local_chat.py) 和 [qwen_voice.py](../live/qwen_voice.py)。这是版本与文件布局记录。仓库没有分发自定义 Strata 预处理产物或它们的完整制备脚本。直接下载 GGUF 还不足以启动内置服务。

已有本机 Strata 服务时，可在 [config.toml](../config.toml) 中将 `chat.strata_port` 改为该服务的端口，服务需在 127.0.0.1 上且只暴露 `qwen4-35b-a3b-ud-iq4_xs`。如果服务需要密钥，使用进程环境变量 `VELA_STRATA_API_KEY`，不要写入配置文件。外部服务可跳过本项目的内置 Strata 目录，仍须本地语音依赖与模型。

## 3 · 准备好环境后

先退出其他占用大量显存的模型实例。使用 `Start-Voice.cmd` 或下列命令启动，后者便于观察加载错误。

```powershell
.\.tools\runtime\cpython-3.11-windows-x86_64-none\python.exe -B -X utf8 live/voice_app.py
```

等待语音球变蓝后单击才开启麦克风。右键退出。模型加载失败时优先核对路径、依赖和显存，内置服务运行日志位于 `private/strata/`。详细操作与回放入口见[语音说明](VOICE.md)。
