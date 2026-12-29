[![VelaDialogue · 听完，再接话。](site/brand/banner.png)](https://alano-ai.github.io/VelaDialogue/)

<div align="center">

**[在线试听](https://alano-ai.github.io/VelaDialogue/#listen) · [Windows 版本列表](https://github.com/Alano-ai/VelaDialogue/releases) · [安装与模型](docs/SETUP.md) · [English](docs/EN.md) · [参与讨论](https://github.com/Alano-ai/VelaDialogue/discussions)**

[![Windows tests](https://github.com/Alano-ai/VelaDialogue/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/Alano-ai/VelaDialogue/actions/workflows/test.yml)
[![v1.0.0](https://img.shields.io/badge/Windows-v1.0.0-7966c9)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-Apache--2.0-2d827b)](LICENSE)

</div>

# VelaDialogue · 本地普通话语音对话

“假如今天是星期五……” 停一下，再问 “那后天是星期几？”

VelaDialogue 会在停顿时准备回复。你接着说，它会撤回还没播出的草稿，把两段话一起识别。它已经开始说时，你也可以开口打断。对话、识别和语音合成可以分别更换，内置组合部署后可离线运行。

![Rust 语音球从左到右为待机、倾听、思考、回答](docs/orb-states.png)

## 在 Windows 上开始

将 `VelaDialogue-v1.0.0-Windows.zip` 完整解压到可写目录。成品包内含 Rust 语音球、设置窗口和音频库。首次安装需要联网获取 Python、依赖、推理引擎和模型。包里不含模型权重。请查看[安装说明](docs/SETUP.md)和[第三方资源](THIRD_PARTY.md)。

| 入口 | 用途 |
| --- | --- |
| [Preview-Orb.cmd](Preview-Orb.cmd) | 只看动画，模拟六种状态。无需模型，不使用麦克风或扬声器 |
| [Start-Voice.cmd](Start-Voice.cmd) | 启动正式语音球。新目录默认安装 CPU 组合 Qwen2.5 0.5B + MeloTTS。模型与引擎约 936 MB，建议预留 4 GB |
| [Setup-Qwen4.cmd](Setup-Qwen4.cmd) | 安装并选中 Strata + Qwen4 35B A3B + Serena 1.7B。参考显卡 RTX 3090 24 GiB，需能运行 CUDA 13 引擎，建议预留 75 GB |
| [Models.cmd](Models.cmd) | 更换模型、音频设备、语速和外观，管理隐私、会话历史与长期记忆 |

**默认关麦。** 预热完成后单击或按空格接通，再次操作挂断。按住左键拖动。说“等一下”或按 Esc 打断。右键语音球或托盘图标打开菜单，选择设置或退出。全局通话快捷键需主动开启。[详细操作与排查](docs/VOICE.md)

仅获取源码时，需要带链接器的 Windows x64 Rust 工具链，以及支持 Direct3D 12 或 Vulkan 的图形适配器。先运行 [Build-Orb.cmd](Build-Orb.cmd)。已有三个桌面编译产物的 ZIP 可以直接启动。[构建与预览](orb/README.md)

## v1.0.0 有哪些变化

- **桌面端**　Rust + wgpu 绘制透明语音球。优先使用 DirectComposition，提供兼容渲染路径。原生设置窗口支持 4 套配色、大小、透明度、位置、待机帧率、字幕和性能数据。
- **声音**　WASAPI 共享模式在专用线程采集与播放。可选设备、自动重连或切换到兼容路径。语音检测结合普通话句尾、停顿习惯和回声参考区分接话、附和与打断。
- **对话**　可以选择更耐心或更快的接话策略，调整语速与风格。内置组合可在途中准备回答，最终文字一致才允许播放。遇到更正会更新当次临时事实，较早话题保留有限摘录。可直接计算简单的两数算式和有明确前提的星期问题。
- **模型**　支持本地 GGUF、专用 Strata 或自选的本机 OpenAI 兼容服务。可分别选 SenseVoice 或 Whisper、VITS 或 Qwen3-TTS。保存后在待机时生效。通话中的修改会等到挂断。

![本机模型设置界面，示例为高配组合](docs/settings.png)

### 本机存放什么

程序不保存通话音频。默认把最近 100 条问答以明文写入 `private/conversations.json`，记录上限可调。无记录模式停写新对话，已有内容可在会话历史中清空。挂断会清空当前对话的临时上下文。

长期记忆默认关闭。开启后可说“记住我叫小林”或“忘记我的名字”，也可以在设置中编辑 `private/memory.json`。向自选服务共享长期记忆需另行开启。自选服务会收到当前转写、交流偏好和相关上下文，可能自行记录或转发。[数据边界](SECURITY.md)

## 试听与实测

[句中停顿](https://alano-ai.github.io/VelaDialogue/?clip=pause#listen) · [故事中途打断](https://alano-ai.github.io/VelaDialogue/?clip=stop#listen) · [薄荷发芽](https://alano-ai.github.io/VelaDialogue/?clip=mint#listen) · [放轻语气](https://alano-ai.github.io/VelaDialogue/?clip=calm#listen) · [37 秒历史演示](https://alano-ai.github.io/VelaDialogue/#film)

以上为旧版精选合成回放，Ryan 朗读虚构输入，Serena 合成回答。[制作方法和已知失败案例](docs/DEMO.md)

下面为 v1.0.0 解压包中的实机模型与 Rust 虚拟音频回放。12 个常规场景各重复两次，另有 6 个含停顿或更正的场景各重复两次。首声从输入尾音算到首个可听输出采样。P95 仅计常规场景。提前提交统计覆盖全部场景。

| 组合 | 首声中位数 | P95 | 提前提交 |
| --- | ---: | ---: | ---: |
| CPU 轻量版 | 744 ms | 990 ms | 0/36 |
| Qwen4 + Serena | 989 ms | 1,362 ms | 0/36 |

两套预设各有 2 条常规输入直接使用本地计算。只统计剩余 22 条模型回答时，中位数分别是 795 和 998 毫秒。

另用新合成的声音各做 18 轮[连续通话](benchmarks/continuous-v1.csv)，保留上下文并等每次回答播完。初测时两套预设都在一次改口时抢话，后续还复现了起句的“嗯”被单独提交。调整后最后一轮复测各完成 18/18 轮，首声中位数为 CPU 901 毫秒、高配 1,348 毫秒。高配有一段回答出现 90 毫秒的空队列。

这组数据用于同机调优，受后台负载、发言长度和采样随机性影响。它不能说明回答是否正确，也不包含真实房间、声卡或扬声器的延迟。[完整验收与限制](docs/ACCEPTANCE.md) · [安装包逐轮数据](benchmarks/native-v1.csv) · [优化前后对照](benchmarks/voice-v1.csv) · [打断与噪声](benchmarks/interrupt-v1.csv) · [复测方法](benchmarks/README.md)

```powershell
.\Models.cmd doctor
# 退出正式语音球后，用合成输入跑一轮，不开麦
.\Models.cmd probe
# Python 3.11，仅用标准库复算已附带的统计
python benchmarks/summarize_v1.py
```

## 参与项目

欢迎提交一段虚构台词、停顿时长和复现步骤。请避免公开上传私人录音、聊天记录、配置或密钥。

[提交问题](https://github.com/Alano-ai/VelaDialogue/issues/new/choose) · [贡献指南](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [宣传素材](docs/launch/README.md) · [更新记录](CHANGELOG.md)

自研代码使用 [Apache-2.0](LICENSE)。模型、音色和运行时遵循[各自条款](THIRD_PARTY.md)。安全问题请走[私密报告渠道](SECURITY.md)。
