<p align="center"><img src="docs/voice-orb.png" width="116" alt="VelaDialogue 语音球"></p>

# VelaDialogue

**说到一半停一下，AI 该等还是该接话？**

VelaDialogue 是一个本地普通话语音对话研究原型。它在停顿时提前准备回复，等判断对方说完才播放。用户继续说时，系统撤回没播出的音频，把前后两段一起识别。

[English](docs/EN.md) · [运行环境](docs/SETUP.md) · [复测报告](docs/TURN_TIMING.md) · [逐轮数据](benchmarks/turns.csv) · [Apache-2.0](LICENSE)

## 在 Windows 上开始

[下载源码 ZIP](https://github.com/Alano-ai/VelaDialogue/archive/refs/heads/main.zip)，完整解压到可写目录。第一次需要联网，请先查看[第三方来源](THIRD_PARTY.md)。

| 想做什么 | 双击哪个文件 |
| --- | --- |
| 先体验一轮语音对话 | **[Start-Voice.cmd](Start-Voice.cmd)** 自动安装 CPU 版，使用 Qwen2.5 0.5B 和 MeloTTS，模型与推理引擎约 820 MB |
| 复用原实验组合 | **[Setup-Qwen4.cmd](Setup-Qwen4.cmd)** 安装 Strata、Qwen4 和 Serena 1.7B，参考显卡 RTX 3090 24 GiB，建议预留 75 GB |
| 换成自己的模型 | **[Models.cmd](Models.cmd)** 选择 GGUF、已运行的本机 OpenAI 兼容服务，或单独换识别模型和音色。保存后退出语音球再启动 |

等语音球变蓝后单击开麦，说“等一下”可打断，右键退出。已配置的旧版沿用 Qwen4 + Serena。两套预设共享接话、回声判断与播放逻辑。轻量版适合验证流程，下方延迟数据来自原实验组合。[安装、共享库、命令行和故障排查](docs/SETUP.md)

## 同一段录音，两种结果

> 假如今天是星期五……那后天是星期几？

旧版在停顿处提交了前半句。等用户继续说，系统取消了尚未播出的回复，最后只把“那后天是星期几”交给模型。新版把整句交给模型，回答“后天是星期日”。

这也是为什么我们分别记录**过早提交**和**提前出声**。用户没听到抢话，系统也可能已经丢掉了半句话。

## 第一阶段结果 · v0.1.0

在 Windows 和单张 RTX 3090 上，以相同的合成普通话语音、前文和模拟播放回调，对比改动前后的本地系统。

| 指标 | 改动前 | v0.1.0 |
| --- | ---: | ---: |
| 尾音到首声中位数 | 1,227 ms | **830 ms** |
| 尾音到首声 P95 | 1,397 ms | **1,099 ms** |
| 1 秒内开始出声 | 0/24 | **20/24** |
| 长停顿时提前提交 | 4/4 | **0/4** |
| 口语题提前提交 | 5/10 | **0/10** |

延迟来自 12 个场景各两轮的预热回放，不含物理声卡。长停顿和口语题单列。38 条配对输入中两版都没有提前出声。另测 9 条加长停顿的输入，新版都等到了句尾。所有样本都用于调试，不能代表独立评测或真实房间。预生成会增加无效计算，本轮未测整轮能耗。

## 复算与测试

**复算数据**　只需 Python 3.11 标准库。克隆后在仓库根目录运行，无需显卡、麦克风或模型。

```sh
git clone https://github.com/Alano-ai/VelaDialogue.git
cd VelaDialogue
python benchmarks/summarize.py
```

**验证代码**　参照[无模型测试](docs/SETUP.md#tests)运行 52 项单测，覆盖撤回草稿、续说、回声、打断、播放队列、日志、安装校验和模型切换。

## 系统如何接话

```mermaid
flowchart LR
    A[麦克风] --> B[回声抑制] --> C[Silero + SenseVoice]
    C --> D[普通话断句与停顿历史]
    D -->|候选文本| E[本机对话模型]
    E -->|短句和语气| F[语音合成] --> G[暂存音频]
    D -->|说完才放行| G
    D -->|继续说就撤销| G
    G --> H[扬声器]
    H -.播放参考.-> B
```

[断句规则](live/voice_turns.py)使用转写文本、静音长度和本轮停顿历史。[会话控制](live/voice_session.py)把生成与播放分开，利用任务编号拒收过期音频。[回声处理](live/echo_guard.py)使用扬声器参考信号区分回放和插话。用户说“等一下”时可取消回答，短暂附和可恢复播放。

## 已配置环境的操作

双击 [Start-Voice.cmd](Start-Voice.cmd) 启动本地语音球。再次启动会唤起原窗口。启动时麦克风关闭。

- 灰色表示预热，蓝色表示待机。变蓝后单击球体或按空格开始对话，再次操作结束对话。
- 青色表示聆听，橙紫色表示思考，紫色表示回答。波纹随麦克风或播放音量变化。红色表示出错。
- 直接开口或按 Esc 打断。按住左键拖动，右键单击或 Alt+F4 退出。
- [config.toml](config.toml) 中的 `voice.interruptions` 默认为 true。改为 false 并重启可关闭语音和 Esc 打断，仍可结束通话。

后台在 `private/conversations.json` 中明文保留最近 100 轮问答。每条含时间、问题、已播完的语段及状态。停止指令和简短附和不单独计数。结束对话会清空模型会话历史，日志跨重启保留。程序不保存通话录音，日志目录已排除在 Git 之外。

高配预设自动启动本机 Strata，使用 **Qwen4-35B-A3B UD-IQ4_XS** 对话和 **Qwen3-TTS 1.7B Serena** 合成语音。每轮根据最近四轮上下文和当前问题选择自然语气。将 [config.toml](config.toml) 中的 `voice.dynamic_tone` 改为 false 可使用固定语气。退出语音球时自动关闭本次启动的 Strata。详见[语音参数和运行说明](docs/VOICE.md)、[Qwen4 部署](docs/QWEN4.md)与[验收标准](docs/ACCEPTANCE.md)。

[Serena 0.6B 与 1.7B 本机对照](docs/SERENA.md)包含语气盲听和自动打断复测记录。

## 复用与模型适配

- [断句和接话](live/voice_turns.py)、[回声判断](live/echo_guard.py)和[会话与播放](live/voice_session.py)负责协调输入、生成和输出。接话策略目前针对普通话设计。
- [对话后端](live/local_chat.py)保留 Strata 的 Qwen4 专用配置。[通用接口](live/compat.py)支持直接加载兼容的 GGUF 或通过本机服务指定模型 ID。[语音适配](live/providers.py)提供 SenseVoice、Whisper、VITS 和 Qwen3-TTS CustomVoice。
- [语气处理](live/delivery.py)让对话模型在正文前选择语气，再将标记转换为 Serena 的合成指令。适配其他模型时，需要验证上下文传递、流式文本、取消生成和语气标记处理。可先关闭动态语气，单独验证对话能力。

## 相关工作与下一步

[LiveKit](https://docs.livekit.io/agents/logic/turns/tuning/) 已支持提前生成和打断调优，[Pipecat Smart Turn](https://docs.pipecat.ai/api-reference/server/utilities/turn-detection/smart-turn-overview) 用音频模型判断说话人是否讲完，[RealtimeVoiceChat](https://github.com/KoljaB/RealtimeVoiceChat) 展示了可打断的语音对话流水线。VelaDialogue 关注普通话规则、可撤销播放和同机推理的配合，当前数据只比较本项目的两个配置。

下一步优先用未参与调试的真人普通话、真实外放和不同设备复测，记录误抢话、漏听、答案准确率与每轮能耗。欢迎按[贡献指南](CONTRIBUTING.md)提交可复现的反例。

## 许可与隐私

仓库中的自研代码按 [Apache-2.0](LICENSE) 发布。模型、预置音色、运行时和第三方依赖各有独立条款，见[第三方说明](THIRD_PARTY.md)。请勿向公开工单上传私人录音、会话日志或密钥。安全问题请使用[私密报告渠道](SECURITY.md)。
