# 参与 VelaDialogue

最有帮助的反馈是一段能复现问题的普通话例句。请用自己编写的虚构台词代替真实聊天记录。比如“我改一下……〔停 450 ms〕……下周五才有空”。说明你希望助手在哪里等、在哪里开口，以及实际发生了什么。

1. 写明系统、显卡、模型版本、耳机或外放，区分真人体验与合成回放。不要粘贴机器名、完整日志或录音。
2. 修改接话逻辑时，同时测试完整问句、未完成的条件句、句中停顿、附和、明确打断和纯回声。用[无模型测试](docs/SETUP.md#tests)添加回归用例。
3. 比较时报告样本量、P50、P95 和失败次数。说明从何时计时、是否预热、是否包含物理播放。不要只选最快的一轮。
4. 提交前运行 `python -m unittest discover -s live -p "test_*.py"` 、`python benchmarks/summarize.py`、`python benchmarks/summarize_v1.py` 和 `python -X utf8 benchmarks/check_site.py`。改动 Rust 时请同时运行[工作区检查](orb/README.md)。检查暂存区只包含你有权提交的源码、文档或非敏感测试数据。

以小范围的拉取请求提交改动，说明权衡与未验证的部分。贡献适用本项目的 [Apache-2.0 许可](LICENSE)。安全问题见 [SECURITY.md](SECURITY.md)。
