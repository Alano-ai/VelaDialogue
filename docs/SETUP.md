# Windows 部署与模型切换

<a id="runtime"></a>
## 开始对话

从 [GitHub 下载 ZIP](https://github.com/Alano-ai/VelaDialogue/archive/refs/heads/main.zip) 并完整解压到可写的短路径，例如 `D:\VelaDialogue`。首次安装需要联网。请先阅读[第三方说明](../THIRD_PARTY.md)。两个入口选一个即可。

| 入口 | 默认组合 | 需要准备 |
| --- | --- | --- |
| [Start-Voice.cmd](../Start-Voice.cmd) | Qwen2.5 0.5B Q4_K_M + MeloTTS，CPU | 新目录自动安装，模型与引擎约 820 MB，另需 Python 与依赖。建议预留 4 GB |
| [Setup-Qwen4.cmd](../Setup-Qwen4.cmd) | Strata + Qwen4 35B A3B UD-IQ4_XS + Serena 1.7B | 确认大文件下载后安装并选中该组合。建议总计预留 75 GB，模型盘约 58 GB。参考机器为 RTX 3090 24 GiB，需能运行 CUDA 13 引擎的驱动 |

两条路线都使用 Silero 和 SenseVoice。轻量模型适合先体验交互，回答能力、音质和延迟会随设备和模型改变。首次预热完成后语音球变蓝，单击或按空格开始，再次操作挂断。说“等一下”或按 Esc 打断，右键退出。之后直接双击 Start-Voice.cmd。

脚本面向 Windows x64，使用已有的 curl.exe、Windows PowerShell 和 .NET 压缩库。在项目 `.tools` 中准备 [uv](https://docs.astral.sh/uv/guides/install-python/)、Python 3.11、独立环境和推理引擎。不会安装驱动、修改系统 PATH 或更改执行策略。完整安装后可离线使用内置组合。不要移动已安装的虚拟环境。换目录时重新解压源码并复用共享模型库。

## 切换模型

打开 [Models.cmd](../Models.cmd)。顶部按钮可恢复整套预设，下面可以单独换三项。保存前检查本机必需文件。**完全退出原来的语音球，再双击 Start-Voice.cmd**。重复启动只会唤起已有窗口。选择保存在 `private/model-selection.json`，不会写进 Git。设置窗口本身不加载模型或打开麦克风。

| 要更换的部分 | 操作 |
| --- | --- |
| GGUF 对话 | 先装轻量版。选择 GGUF，浏览到支持聊天模板的文件。内置 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) 使用 CPU、4 线程和 4096 上下文。请先用单文件指令模型，分片、架构和模板需引擎支持 |
| 本机服务 | 先在 Ollama、LM Studio 或其他兼容服务中准备好模型。选“本机服务”，填入含端口的地址，例如 `http://127.0.0.1:11434/v1` 或 `http://127.0.0.1:1234/v1`，点“读取列表”或手动填入精确 ID。可以继续用 Serena |
| Strata | 选择专用 Qwen4 后端。高级端口配置见 [Qwen4](QWEN4.md)。切换到其他模型请使用 GGUF 或本机服务 |
| 识别 | 选择 SenseVoice 或 sherpa-onnx 兼容的多语 Whisper 目录。前者放 `model.int8.onnx`，后者放 `encoder.onnx` 和 `decoder.onnx`，都需对应的 `tokens.txt`。识别语言为中文 |
| 语音合成 | VITS 选择 sherpa-onnx 中文 ONNX 文件，同目录需匹配的 `tokens.txt` 和 `lexicon.txt`，音色编号从 0 开始。Qwen3-TTS 选择 CustomVoice 目录和预置音色，支持 1.7B 或自备 0.6B。目录留空时按规模使用共享库。仅 1.7B 启用动态语气 |

本机服务需接受 `POST /v1/chat/completions` 的聊天消息与 `stream=true`，返回 SSE 的 `delta.content` 或 JSON 的 `message.content`。自动发现需 `GET /v1/models`。若模型长时间思考，请在服务端关闭思考模式。仅连接 HTTP 回环地址，localhost 固定解析到 127.0.0.1，也支持 [::1]。可用进程环境变量 `VELA_LOCAL_API_KEY` 传密钥。外部服务自行管理生命周期，退出语音球不会结束它。服务会收到转写、系统提示和最近四轮上下文，可能自行记录或转发，请核实所选服务的处理方式。

## 共享库与命令行

默认库为用户目录下的 `.cache\VelaDialogue\models`。已存在 `E:\Models\models.json` 时沿用该库。环境变量 `VELA_MODELS` 优先级最高。自定义时每次启动都要提供同一个路径，可在自己的 PowerShell 脚本里设置。相对模型路径以共享库为基准。

~~~powershell
$env:VELA_MODELS = 'D:\Models'
.\Setup.cmd --no-start
.\Models.cmd doctor
.\Models.cmd probe
.\Start-Voice.cmd
~~~

- `Setup.cmd --no-start` 安装或补齐轻量版，不启动窗口。重复安装保留已有选择。在只装过高配版的机器上使用它补齐 CPU 引擎，再到 Models.cmd 切换。
- `Setup.cmd --serena --no-start` 另装 CUDA 语音依赖和 Serena 1.7B，适合搭配已有对话服务。安装后在 Models.cmd 选择音色。
- `Setup-Qwen4.cmd --no-start` 自动安装并选中高配版，会下载缺少的大文件。需要约 37 GB 原始模型，转换另需约 21 GB。原始分片都保留。
- `Models.cmd use starter` 或 `Models.cmd use qwen4` 选中已安装预设。`$env:VELA_PROFILE = 'starter'` 或 `'qwen4'` 可临时覆盖启动选择，清除后恢复已保存配置。
- `Models.cmd list http://127.0.0.1:11434/v1` 查询本机模型 ID。`Models.cmd doctor` 检查路径，不能保证模型兼容。退出语音球后运行 `Models.cmd probe`，使用合成中文跑一轮真实识别、对话、合成和模拟播放，不调用声卡，不保存对话。若选择外部服务会向它发送测试文本。

## 安装失败时

[下载清单](../deploy/assets.json) 固定模型、推理引擎版本、大小和 SHA-256。下载中断后重跑同一安装入口，可接续临时文件。校验不符的已有文件不会被覆盖。先检查是否下载了 Git LFS 指针、路径是否正确，必要时改用空库。MeloTTS 的上游 model.int8.onnx 在库内保存为 verified.int8.onnx。uv 压缩包也单独校验，Python 直接依赖见 [CPU](../deploy/desktop.txt) 和 [GPU](../deploy/gpu.txt)，间接依赖由 uv 解析。

若高配安装失败，请先看终端中首个报错，检查模型盘和项目盘可用空间、网络、显卡及驱动兼容性。GGUF 加载日志在 `private/llama.log`，Strata 日志在 `private/strata/`。仅共享脱敏错误信息。旧版实验机保留原 `.tools/runtime`，此运行时优先于新环境。首次安装脚本不会主动结束正在运行的会话。

<a id="tests"></a>
## 无模型测试

Python 3.11 可以直接运行 `python benchmarks/summarize.py` 复算[已发布数据](../benchmarks/README.md)。在 Windows x64 的独立测试环境中运行以下命令。单测采用离屏 Qt、内存音频和模拟响应，不会下载模型、启动推理服务或开启麦克风。

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s live -p "test_*.py"
~~~
