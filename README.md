[![VelaDialogue · 听完，再接话。](site/brand/banner.png)](https://alano-ai.github.io/VelaDialogue/)

<div align="center">

**[官网试听](https://alano-ai.github.io/VelaDialogue/#listen) · [37 秒演示](https://alano-ai.github.io/VelaDialogue/#film) · [下载 Windows 版](https://github.com/Alano-ai/VelaDialogue/releases/download/v0.2.0/VelaDialogue-v0.2.0-Windows.zip) · [English](docs/EN.md) · [参与讨论](https://github.com/Alano-ai/VelaDialogue/discussions)**

[![Windows tests](https://github.com/Alano-ai/VelaDialogue/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/Alano-ai/VelaDialogue/actions/workflows/test.yml)
[![Research preview](https://img.shields.io/badge/preview-v0.2.0-7966c9)](https://github.com/Alano-ai/VelaDialogue/releases/tag/v0.2.0)
[![License](https://img.shields.io/badge/license-Apache--2.0-2d827b)](LICENSE)

</div>

# VelaDialogue · 本地普通话语音对话

“假如今天是星期五……” 停一下，再问 “那后天是星期几？”

如果助手在停顿时就把前半句当成完整问题，后半句可能丢掉关键条件。**VelaDialogue 在停顿时准备回复，等你说完才播放。** 你继续说，它会撤回没播出的草稿，把两段话一起识别。它已经开始回答时，也可以直接开口打断。

这个开源研究框架面向 Windows x64。你可以复用普通话断句、回声判断、可撤销播放和对话上下文管理，单独选择本地对话模型、语音识别和合成音色。

## 先听四段对话

| 场景 | 试听时留意什么 |
| --- | --- |
| [▶ 句中停顿](https://alano-ai.github.io/VelaDialogue/?clip=pause#listen) | “星期五”之后插入 640 毫秒静音，听回答有没有保留前提。 |
| [▶ 中途打断](https://alano-ai.github.io/VelaDialogue/?clip=stop#listen) | 故事刚讲到小狐狸，说一句“等一下”，听原回答在哪里停。 |
| [▶ 顺着聊下去](https://alano-ai.github.io/VelaDialogue/?clip=mint#listen) | “我的薄荷终于发芽了。”听助手追问了什么。 |
| [▶ 放轻语气](https://alano-ai.github.io/VelaDialogue/?clip=calm#listen) | “今天有点累。”听一句简短的回应。 |

这是四段精选**合成回放**。Ryan 朗读虚构输入，SenseVoice 转写，Qwen4 生成回答，Serena 合成输出。保留每段内部的停顿和等待，未使用私人录音。长停顿和自我修正仍可能触发抢话。[演示方法与失败案例](docs/DEMO.md) · [下载 MP4](https://alano-ai.github.io/VelaDialogue/media/VelaDialogue.mp4)

## 在 Windows 上开始

[下载 v0.2.0 ZIP](https://github.com/Alano-ai/VelaDialogue/releases/download/v0.2.0/VelaDialogue-v0.2.0-Windows.zip) 并完整解压到可写目录。首次安装需联网，请先查看[第三方来源](THIRD_PARTY.md)与[版本校验值](https://github.com/Alano-ai/VelaDialogue/releases/tag/v0.2.0)。选一个入口即可。

| 你的目标 | 双击 | 运行条件 |
| --- | --- | --- |
| 先用 CPU 体验 | [Start-Voice.cmd](Start-Voice.cmd) | 首次自动安装 Qwen2.5 0.5B + MeloTTS。模型与引擎约 820 MB，另需 Python 和依赖，建议预留 4 GB。 |
| 复用演示组合 | [Setup-Qwen4.cmd](Setup-Qwen4.cmd) | Strata + Qwen4 35B A3B UD-IQ4_XS + Serena 1.7B。参考显卡 RTX 3090 24 GiB，需兼容 CUDA 13 的驱动，建议预留 75 GB。 |
| 安装后换模型 | [Models.cmd](Models.cmd) | 选择兼容 GGUF、本机 OpenAI 兼容服务或 Strata。保存后完全退出语音球，再运行 Start-Voice.cmd。 |

语音球变蓝后单击或按空格开麦，再次操作挂断。说“等一下”或按 Esc 打断，右键退出。打断默认开启，可在 [config.toml](config.toml) 设置 `voice.interruptions = false` 并重启。

**隐私**　桌面端默认不开麦，不保存通话录音。最近 100 轮问答以明文保存在 `private/conversations.json`。自选服务会收到转写及最近四轮上下文，请先了解服务的记录和转发方式。

[安装与故障排查](docs/SETUP.md) · [语音参数](docs/VOICE.md) · [Qwen4 部署](docs/QWEN4.md) · [Serena 两种规模对照](docs/SERENA.md)

## 复用自己的模型

- **对话**　用 [llama.cpp 或回环 HTTP 接口](live/compat.py) 接入 GGUF、Ollama、LM Studio 等本机服务。[Strata 后端](live/local_chat.py) 保留专用 Qwen4 配置。
- **识别与合成**　[语音适配器](live/providers.py) 支持 SenseVoice、兼容的 Whisper、VITS 和 Qwen3-TTS CustomVoice。1.7B 可根据上下文选择轻度[语气指令](live/delivery.py)，可在配置里关闭。
- **接话**　[语音活动与断句](live/voice_turns.py) 结合转写、静音长度和停顿历史判断句尾。[会话控制](live/voice_session.py) 分开处理生成和播放，用任务编号拒收过期音频。[回声判断](live/echo_guard.py) 参考扬声器信号，帮助区分外放和插话。

```mermaid
flowchart LR
  A[语音输入] --> B[回声判断与识别] --> C[句尾判断]
  C -->|候选文本| D[对话模型] --> E[语音合成] --> F[暂存音频]
  C -->|说完才播放| F
  C -->|继续说就撤回| F
  F --> G[扬声器]
  G -.播放参考.-> B
```

设置进程变量 `VELA_MODELS` 可复用共享库。运行 `Models.cmd doctor` 检查文件。退出语音球后运行 `Models.cmd probe`，用合成输入和模拟播放跑一轮，不打开麦克风。

## 实验结果与边界

下表来自 **v0.1.0 历史实验**，使用相同输入和前文，在 Windows、单张 RTX 3090、Qwen4 与 Serena 上比较两版接话逻辑。数字不代表当前演示、CPU 版或其他模型的表现。

| 指标 | 改动前 | v0.1.0 |
| --- | ---: | ---: |
| 尾音到首声中位数 | 1,227 ms | **830 ms** |
| 尾音到首声 P95 | 1,397 ms | **1,099 ms** |
| 1 秒内开始出声 | 0/24 | **20/24** |
| 长停顿时提前提交 | 4/4 | **0/4** |
| 口语题提前提交 | 5/10 | **0/10** |

延迟来自 12 个场景各两轮预热合成回放，不含物理声卡。长停顿与口语题单列。38 条配对输入中两版都没有提前出声，但旧版有 9 次过早提交。区分这两项有助于发现助手尚未发声、却已丢掉前半句话的情况。样本用于调试，未测整轮能耗，提前生成可能浪费算力。

[复测报告](docs/TURN_TIMING.md) · [逐轮数据](benchmarks/turns.csv) · [复算说明](benchmarks/README.md) · [验收标准](docs/ACCEPTANCE.md)

```powershell
# Python 3.11。复算统计只需标准库
python benchmarks/summarize.py
# 在独立测试环境中运行，无需模型或音频设备
python -m pip install -r requirements-test.txt
python -B -X utf8 -m unittest discover -s live -p "test_*.py"
```

## 参与研究

[LiveKit](https://docs.livekit.io/agents/logic/turns/tuning/) 支持提前生成与打断调优，[Pipecat Smart Turn](https://docs.pipecat.ai/api-reference/server/utilities/turn-detection/smart-turn-overview) 用音频模型判断句尾，[RealtimeVoiceChat](https://github.com/KoljaB/RealtimeVoiceChat) 展示了可打断的语音流水线。我们关注普通话规则、可撤销播放和同机推理的配合，现有实验只比较本项目内部版本。

最有用的反馈是一句可复现的虚构台词、停顿时长和使用设备。下一步希望在未参与调试的普通话样本、真实外放和不同硬件上复测抢话、漏听、准确率与能耗。

[提交问题](https://github.com/Alano-ai/VelaDialogue/issues/new/choose) · [贡献指南](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [宣传素材](docs/launch/README.md) · [更新记录](CHANGELOG.md)

自研代码使用 [Apache-2.0](LICENSE)。模型、音色和运行时遵循[各自条款](THIRD_PARTY.md)。请勿公开上传私人录音、会话日志或密钥。安全问题请走[私密报告渠道](SECURITY.md)。
