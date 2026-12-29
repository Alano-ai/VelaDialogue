# 四段普通话回放 · Demo notes

[播放完整视频](https://alano-ai.github.io/VelaDialogue/#film) · [English player](https://alano-ai.github.io/VelaDialogue/?lang=en#film) · [中文字幕](../site/media/zh.vtt) · [English captions](../site/media/en.vtt)

## 录制方法

从 9 次本机合成回放中选取 4 段。Windows、单张 RTX 3090 24 GiB，代码版本 [c5e3ec5](https://github.com/Alano-ai/VelaDialogue/commit/c5e3ec56c0738e7f16664e55fd4c7e2b27dd6450)。输入是 Qwen3-TTS CustomVoice 的 Ryan 预置音色朗读的虚构台词。通过内存帧模拟麦克风与扬声器，运行 Silero、SenseVoice、接话逻辑、Strata 上的 Qwen4 35B A3B UD-IQ4_XS 和 Serena 1.7B。没有采集真人声音或读取会话记录。

视频使用录制时的 Qt 语音球随回放重绘，附波形、中文台词与英文翻译。v1.0.0 使用 [Rust 语音球](../orb/README.md)，可选字幕和性能面板。这段历史演示保留录制时的界面和计时。音频做了音量归一化和编码，片头、片尾与场景之间加了空白。单段内没有缩短等待时间。字幕为人工标记，标点按可读性调整。

## 台词与观察

| 片段起点 | 合成输入 · Ryan | 已播放回答 · Serena |
| --- | --- | --- |
| [00:02.32](https://alano-ai.github.io/VelaDialogue/?clip=pause#listen) | 假如今天是星期五，〔插入 640 ms 静音〕那后天是星期几？ | 那后天就是星期日呀。 |
| [00:10.48](https://alano-ai.github.io/VelaDialogue/?clip=stop#listen) | 给我讲个关于月亮和小狐狸的睡前故事吧。〔助手开始回答后〕等一下。 | 从前有一只小狐……〔停下〕 |
| [00:19.56](https://alano-ai.github.io/VelaDialogue/?clip=mint#listen) | 我的薄荷终于发芽了。 | 种了多久才冒出来的呀？ |
| [00:26.44](https://alano-ai.github.io/VelaDialogue/?clip=calm#listen) | 嗯，今天有点累，只想安静一会儿。 | 那就好好地休息一下吧。 |

第一段在续说时撤回了针对“假如今天是星期五”的草稿。第二段在首声约 1.48 秒后插入预先合成的“等一下”，由系统处理暂停和停止。它能演示语音打断的处理过程，无法验证真实外放、房间混响或背景人声下的表现。

## 失败案例

有一次“我种了两个月的薄荷……”开头被识别为“嗯”，助手过早回应。另一次“我想喝杯咖啡，算了，还是喝茶吧”中途触发了对咖啡的回应。尚不能保证所有犹豫、连续改口或较长停顿都会被正确合并。请勿把精选演示当成成功率统计。历史性能数据和计算方法见[独立实验报告](TURN_TIMING.md)。

退出语音球后执行 `Models.cmd probe` 可用当前选定模型跑一轮合成回放。该命令验证本机链路，不会逐字复刻视频。详见[部署说明](SETUP.md)。

## English

Four selected takes from nine synthetic replays on Windows with an RTX 3090. Ryan and Serena are preset synthetic voices. The recorded pipeline used real inference with simulated audio devices. The rendered orb and bilingual captions illustrate playback. The in-app interface only shows the orb. Audio levels were adjusted without shortening the waits inside each take. The first clip includes 640 ms of inserted silence. The stop command in the second begins about 1.48 seconds after the reply starts.

Two other takes exposed premature responses, one after a fragment recognized as a filler and one during a correction from coffee to tea. These clips illustrate behavior, not success rates or real speaker echo performance. The separate v0.1.0 [timing dataset](../benchmarks/README.md) uses different inputs.
