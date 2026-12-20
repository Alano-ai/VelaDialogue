# VelaDialogue 语音实验 · S1

## 使用

以下参数针对高配预设。轻量版与自选模型见[部署说明](SETUP.md)。

[Qwen4 + Strata](QWEN4.md) 负责本地对话，**Qwen3-TTS 1.7B CustomVoice · Serena** 负责发声。双击 [Start-Voice.cmd](../Start-Voice.cmd)，变蓝后单击语音球开始。启动时麦克风关闭。需要 CUDA。

语音输入为 16 kHz，输出为 24 kHz，均为单声道。生成过程中分块解码并移除多余的前导静音，保留句内停顿。每个会话只有一个语音合成工作线程，生成任务失效后忽略旧音频。音色由模型提供，不额外变调或添加录制的呼吸音。

本机共享库位于 `E:/Models`。原实验机通过 `models.json` 登记模型，应用按文件路径加载。Qwen4 和默认 Serena 直接从共享库加载。共享权重请勿原地修改。

单击或按空格结束对话，清空本次上下文。后台按一问一答为一条，在 private/conversations.json 保留最近 100 条明文记录，含时间、识别结果、已播完的语段和状态。中断记为 interrupted，失败记为 failed，完整回答记为 complete。日志不会自动送回模型。右键退出时关闭内置服务。

- 语音打断默认开启。无需切换设备模式。问答过程中持续检测语音，检测到开口先暂停回答。识别到“嗯”“对”等简短附和时继续播音，识别到“等一下”等停止指令时取消回答，新的问题会替换旧回答。仅将播完的语段写入上下文。
- 调整 [config.toml](../config.toml) 中 [voice] 下的 interruptions，保存并重启后生效。false 关闭开口打断和 Esc，回答期间的输入会被丢弃，结束对话仍可用。缺少该配置时默认 true。
- 开启打断时，每个输入帧对应采集那一刻的 600 毫秒播放参考，避免界面处理排队时错位。播放波形只在内存中短暂保留。结合延迟、增益、相位和频谱相似度拦截回声，已确认的语音会保留预读部分。房间混响、设备非线性失真、用户和播音同时说话都可能影响判断。声音采集与回放不写入磁盘。
- 当前为普通话原型。语音检测每 32 ms 更新一次，通常连续两帧命中后进入倾听，回答期间根据背景噪声、回声匹配度和音量对较弱的插话等候三至四帧。明显区别于外放的近端信号仍可在两帧后触发。未播放时静音 96 ms 开始转写，回答期间静音 128 ms 开始转写。普通话规则结合问句、条件、数量、连接词和自我修正等线索选择最短等待时间。明确问句或指令通常等 192–256 ms，带句末语气词的普通陈述等 608 ms，其他普通陈述等 736 ms，同一句中已有明显停顿和续说时等 768 ms，明显没说完的句子等 864–1280 ms。单段输入最多约 19 秒，含预留的开头。规则会误判，尤其是嘈杂环境、犹豫或多人同时说话。
- 等待用户说完时，系统可以先让 Qwen4 和 Serena 准备候选回答，保持播放队列暂停。检测到续说后丢弃草稿，用保留的整段声音重新识别，不把被丢弃的片段写入聊天记录。需要等待的条件句推迟准备，明显的拖音和停止指令跳过预生成。已有草稿会等到静音达标且首块音频就绪时再提交，音频过慢时，额外保护最多持续到静音 1024 ms。预生成可能额外消耗算力。
- 识别采用 CPU 双线程，Serena 使用 PyTorch 和 CUDA 合成。语言模型逐步输出文本，遇标点分段合成，播放与后续合成重叠。长时间不输出标点会增加等待。

## Serena 可调项

[config.toml](../config.toml) 的 [voice] 默认选择 tts_size = "1.7B" 和 dynamic_tone = true。模型从共享库 Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice 读取。切换为 "0.6B" 会停用语气指令。修改后完全退出再启动。

对话模型在同一次流式回复里先选语气，再输出正文。输入为本轮文字和最近四轮对话，未额外做声纹或情绪识别。日常、轻柔、明快、平静、玩笑、解释六种轻度语气由 [delivery.py](../live/delivery.py) 映射为简短指令。每次回复内保持一致。标记会在送入合成器和保存日志前剥离。日常或没有有效标记时使用 instruct，留空采用模型默认表达。设置 dynamic_tone = false 可以固定使用 instruct。详见[本机对照](SERENA.md)。

以下为本机代码与权重配置的当前值，供实验选型。语音球没有调参控件。[config.toml](../config.toml) 可调整打断、合成模型、语气指令和本机对话引擎。调整采样时在 [QwenVoice.say](../live/qwen_voice.py) 调用处传参，避免修改共享权重或共享配置。

| 控制项 | 当前值 | 实验含义 |
| --- | --- | --- |
| speaker / language | Serena / Chinese | 默认中文和 Serena，可在 Models.cmd 中选择 9 个预置音色 |
| do_sample | true | 主生成器启用随机采样 |
| temperature | 0.9 | 较低时通常更稳定，较高时变化更多，不直接对应情绪 |
| top_k / top_p | 50 / 1.0 | 限制每步候选数和累计概率范围 |
| repetition_penalty | 1.05 | 调整重复倾向，过强可能影响正常叠词 |
| subtalker_dosample | true | 残差声码采样开关 |
| subtalker_temperature / subtalker_top_k / subtalker_top_p | 0.9 / 50 / 1.0 | 影响声学细节。修改这组采样条件会绕过当前残差预测 CUDA 图，需要重测延迟 |
| max_new_tokens | 每段 160 | 代码覆盖权重默认值，受 256 长度的静态缓存和尾段检查约束，不能孤立提高 |
| 分句 | 软标点至少 16 个有效字符，单段最多 32 字符 | [切句规则](../live/serena.py)影响语气连贯与首段等待。句末标点可提前结束 |
| 前导静音 | 10 ms 分帧，约 −48 dBFS 门限，起音前保留 50 ms | 保留轻辅音，减少无声等待 |
| 分块 | 4 个声码帧起尝试，保留 1 帧，首块至少 200 ms 有效缓冲 | 输出为 24 kHz 单声道。首块更小可能增加解码次数和播放断续 |

可选的 0.6B 的[推理实现](https://github.com/QwenLM/Qwen3-TTS/blob/main/qwen_tts/inference/qwen3_tts_model.py)会忽略 instruct。语速、音高、情绪强度、换气和精确停顿时长没有独立原生旋钮。可以先用短句、措辞和标点调整节奏。没有加入呼吸音或额外变调。

## 本机复测

[查看本次配对测试结果与局限](TURN_TIMING.md)。语气标记或结构化字段不会单独送去朗读。如果模型没有给出可读正文且尚未合成音频，系统会用普通对话提示重试一次。

在项目根目录打开 PowerShell，使用工作区自带的 Python 3.11。测试不会打开麦克风或播放声音。第二条测试需要本机 127.0.0.1 回环访问权限。

~~~powershell
$python = '.\.tools\desktop\Scripts\python.exe'
& $python -B -m unittest discover -s live -p "test_*.py"
& $python -B -X utf8 -u live/bench_voice.py --rounds 20
~~~

回放使用 Serena 合成测试问题，复用同一个合成器回答。若断句早于输入尾音，单列为 early 并排除出延迟统计。计时不含生成测试输入、模型加载和真实设备延迟。输出按顺序给出相对尾音的请求发起、提交和模拟首声时间，三者存在重叠，不能相加。使用真实的生成线程与播放队列，以模拟的音频回调代替声卡，在收到第一段有声采样后结束本轮，不记录会话。

## 本地依赖和授权边界

运行使用项目私有 .tools 下的 Python、PySide6、NumPy、SciPy、sounddevice、ONNX Runtime、sherpa-onnx 2.0.4、Strata 与 CUDA 运行库。首次部署会从上游下载所选资源，已安装后可离线使用内置组合。请保留各自的许可和署名，重新分发前需逐项核对代码、权重、数据与音色授权。

| 资源 | 出处与约束 |
| --- | --- |
| 语音检测 | [Silero Team v6.2](https://github.com/snakers4/silero-vad/tree/v6.2) 的 src/silero_vad/data/silero_vad.onnx 和 [MIT 许可](https://github.com/snakers4/silero-vad/blob/v6.2/LICENSE) 一同置于共享库 snakers4/silero-vad-v6.2，加载时校验 SHA-256 |
| 语音识别 | ASLP-lab 的 [WSYue-ASR / SenseVoice_Small_Yue](https://huggingface.co/ASLP-lab/WSYue-ASR) 经 sherpa-onnx 转换。本地目录名含 2025-09-09。保留 [FunAudioLLM SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall) 与 [Alibaba Group 的模型协议](https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE) 及衍生作者信息 |
| 对话 | [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) 的 [Unsloth UD-IQ4_XS](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad/UD-IQ4_XS)，Apache-2.0，使用 [Strata v0.2.34](https://github.com/Niko1221/Strata/releases/tag/v0.2.34) |
| 默认语音合成 | [Qwen3-TTS-12Hz-1.7B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice/tree/0c0e3051f131929182e2c023b9537f8b1c68adfe)，Apache-2.0，预置 Serena |
| 可选语音合成 | [Qwen3-TTS-12Hz-0.6B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice/tree/85e237c12c027371202489a0ec509ded67b5e4b5)，Apache-2.0，预置 Serena。在共享库 Qwen 下自行准备对应模型 |

本地研究测试不构成对音色权利链的确认。不要把真人录音、私有权重或对话内容加入版本库。
