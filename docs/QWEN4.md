# Qwen4 本地对话

首次运行 [Setup-Qwen4.cmd](../Setup-Qwen4.cmd) 安装并选择高配组合。后续使用 [Start-Voice.cmd](../Start-Voice.cmd) 启动语音球。启动时先让 Strata 加载 Qwen4-35B-A3B UD-IQ4_XS，再预热 Serena 1.7B、SenseVoice 和 Silero。待机后即可单击开麦。右键菜单中的退出操作会关闭应用启动的 Strata 和引擎。重复启动时复用原窗口。

[config.toml](../config.toml) 的 `chat.strata_port = 0` 表示自动管理服务，使用 127.0.0.1 上的临时端口和随机密钥。若手工指定端口，只连接已启动的本机 Strata，密钥可用进程环境变量 `VELA_STRATA_API_KEY` 提供，退出时不关闭该外部服务。两种方式都要求 /v1/models 仅报告 `qwen4-35b-a3b-ud-iq4_xs`。模型不匹配或加载失败时停止初始化。自动模式的运行日志在 `private/strata/server.log` 和 `private/strata/engine.log`。

## 本机文件

- [共享模型库](SETUP.md)中的 `unsloth/Qwen4-35B-A3B-GGUF/UD-IQ4_XS` 对应已校验的[两片文件](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad/UD-IQ4_XS)。第一片已转换为 Strata 运行文件。第二片是引擎按需读取的查找表，运行时必须保留。
- `strata-engine/Qwen4-35B-A3B-UD-IQ4_XS-0.1.84` 存放主干权重、专家配置和推理包。启动不下载模型，也不修改共享权重。
- 项目 `.tools/strata-0.2.34` 存放 [Strata 发布包](https://github.com/Niko1221/Strata/releases/tag/v0.2.34) 中的 Control 和 Qwen4 专用 CUDA 13 引擎 0.1.84。正式启动不依赖历史试验目录。

## 推理设置

[对话后端](../live/local_chat.py) 使用单路推理、4096 词元上下文、INT8 KV 缓存、128 词元预填充分块和自动专家缓存。为共用 RTX 3090 的 Serena 和运行开销预留 6144 MiB。关闭视觉、深度思考和多词元预测。内置服务每 128 个提示词元保留一次检查点，复用相同的系统提示前缀，最多 12 个新词元走短输入路径。单会话不另外保留多会话缓存。手动指定端口的服务仍由外部配置。保留最近至多四轮上下文，并可附带有界的话题摘录和已确认事实。应用默认保留最近 100 轮本地文字，支持关闭记录或单独启用长期记忆，详见[使用说明](VOICE.md)。

以下为早期选型数据，v1.0.0 的计时口径与实测见[验收标准](ACCEPTANCE.md)。

本机选型测试使用 12 组可完整识别的合成输入，每组两轮。预热后尾音至首声的估算中位数为 1149 毫秒，P95 为 1316 毫秒，峰值整卡显存为 21.85 GiB。不包含物理声卡延迟。该数据仅描述选型时的样本。
