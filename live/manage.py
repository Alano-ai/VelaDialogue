"""Choose local backends without touching the microphone or running session."""
import argparse
import os
import sys

import local_env
import settings as cfg
from compat import model_ids


def check(s):
    cfg.validate(s)
    absent = cfg.missing(s)
    if absent:
        raise ValueError("还缺少以下文件，请先完成部署。\n" + "\n".join(absent[:6]))
    if s["voice"] == "serena":
        import importlib.util
        if not ((local_env.tools/"qwen-voice/qwen_tts").is_dir() or importlib.util.find_spec("qwen_tts")):
            raise ValueError("请运行 Setup.cmd --serena 安装 CUDA 语音依赖。")


def dialog():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

    win = QDialog()
    win.setWindowTitle("VelaDialogue · 模型选择")
    win.setMinimumWidth(590)
    win.setStyleSheet("""
        QDialog { background: #101824; color: #f1f5ff; font: 10pt 'Microsoft YaHei UI' }
        QDialog QLabel { color: #d4e0ef; padding: 3px }
        QDialog QComboBox, QDialog QLineEdit, QDialog QSpinBox, QDialog QPushButton {
          background: #1f3045; color: #f2f7ff; border-radius: 5px;
          border: 1px solid #40546a; padding: 6px }
        QDialog QComboBox QAbstractItemView {color: #f2f7ff; background: #1f3045 }
        QDialog QPushButton:hover { background: #365077 }
        QDialog QPushButton#save { background: #82e6cf; color: #0b2531; font-weight: bold }
    """)
    body = QVBoxLayout(win)
    body.setContentsMargins(24, 18, 24, 22)
    body.setSpacing(13)
    title = QLabel("本机模型")
    title.setStyleSheet("font-size: 20pt; font-weight: bold; color: white")
    body.addWidget(title)
    root = QLabel(str(cfg.library()))
    root.setTextInteractionFlags(Qt.TextSelectableByMouse)
    root.setWordWrap(True)
    body.addWidget(root)

    def button(text, fn):
        b = QPushButton(text)
        b.setAutoDefault(False)
        b.clicked.connect(fn)
        return b

    def row(*children):
        panel = QWidget()
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        for child in children:
            layout.addWidget(child)
        return panel

    def combo(options, editable=False):
        box = QComboBox()
        box.setEditable(editable)
        for key, text in options:
            box.addItem(text, key)
        return box

    def picker(field, ext=None):
        def browse():
            if ext:
                path = QFileDialog.getOpenFileName(win, "选择模型", str(cfg.library()), ext)[0]
            else:
                path = QFileDialog.getExistingDirectory(win, "选择模型目录", str(cfg.library()))
            if path:
                field.setText(path)
        return row(field, button("浏览…", browse))

    def discover():
        try:
            ids = model_ids(url.text().strip())
            if not ids:
                raise ValueError("服务尚未提供模型 ID，可手动填写。")
            previous = model.currentText()
            model.clear()
            model.addItems(ids)
            if previous in ids:
                model.setCurrentText(previous)
        except Exception as exc:
            QMessageBox.warning(win, "无法读取列表，可手动填写 ID", str(exc))

    body.addWidget(row(button("轻量 CPU", lambda: populate(cfg.preset("starter"))),
                       button("Qwen4 + Serena", lambda: populate(cfg.preset("qwen4")))))
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setVerticalSpacing(10)
    body.addLayout(form)
    chat = combo([("gguf", "GGUF · llama.cpp CPU"), ("api", "本机服务 · OpenAI 兼容"),
                  ("strata", "Strata · Qwen4 35B A3B")])
    gguf, url = QLineEdit(), QLineEdit()
    model = combo([], True)
    model.lineEdit().setPlaceholderText("输入模型 ID，或从服务读取")
    asr = combo([("sensevoice", "SenseVoice · ONNX"), ("whisper", "Whisper · sherpa-onnx")])
    recognition = QLineEdit()
    voice = combo([("vits", "VITS · CPU"), ("serena", "Qwen3-TTS CustomVoice · CUDA")])
    size = combo([("", "跟随 config.toml"), ("1.7B", "1.7B"), ("0.6B", "0.6B")])
    speaker = combo([], True)
    speaker.addItems(["Serena", "Vivian", "Ryan", "Aiden", "Dylan", "Eric", "Ono_Anna", "Sohee", "Uncle_Fu"])
    custom, vits = QLineEdit(), QLineEdit()
    custom.setPlaceholderText("留空使用共享库中对应规模的目录")
    sid = QSpinBox()
    sid.setRange(0, 65535)
    form.addRow("对话", chat)
    gguf_row = picker(gguf, "GGUF (*.gguf)")
    api_row = row(model, button("读取列表", discover))
    form.addRow("模型文件", gguf_row)
    form.addRow("服务地址", url)
    form.addRow("模型 ID", api_row)
    form.addRow("语音识别", asr)
    form.addRow("识别目录", picker(recognition))
    form.addRow("语音合成", voice)
    voice_dir = picker(custom)
    onnx = picker(vits, "ONNX (*.onnx)")
    for label, field in [("合成文件", onnx), ("音色编号", sid), ("模型规模", size),
                         ("音色", speaker), ("自选目录", voice_dir)]:
        form.addRow(label, field)

    def refresh():
        for field, show in [(gguf_row, chat.currentData() == "gguf"), (api_row, chat.currentData() == "api"),
                            (url, chat.currentData() == "api"), (onnx, voice.currentData() == "vits"),
                            (sid, voice.currentData() == "vits"), (size, voice.currentData() == "serena"),
                            (speaker, voice.currentData() == "serena"), (voice_dir, voice.currentData() == "serena")]:
            form.setRowVisible(field, show)
        win.adjustSize()

    def populate(s):
        for box, key in [(chat, "chat"), (asr, "asr"), (voice, "voice"), (size, "size")]:
            box.setCurrentIndex(box.findData(s[key]))
        for field, key in [(gguf, "gguf"), (url, "url"), (recognition, "recognition"),
                           (vits, "vits"), (custom, "custom_voice")]:
            field.setText(s[key])
        model.setCurrentText(s["model"])
        speaker.setCurrentText(s["speaker"])
        sid.setValue(s["sid"])
        refresh()

    def commit():
        s = dict(chat=chat.currentData(), gguf=gguf.text().strip(), url=url.text().strip(),
                 model=model.currentText().strip(), asr=asr.currentData(), recognition=recognition.text().strip(),
                 voice=voice.currentData(), vits=vits.text().strip(), sid=sid.value(), size=size.currentData(),
                 speaker=speaker.currentText().strip(), custom_voice=custom.text().strip())
        try:
            check(s)
            cfg.save(s)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(win, "没有更改模型", str(exc))
            return
        win.accept()

    chat.currentIndexChanged.connect(refresh)
    voice.currentIndexChanged.connect(refresh)
    note = "保存后退出语音球，再运行 Start-Voice.cmd。此窗口不会下载或加载模型。"
    if os.getenv("VELA_PROFILE"):
        note = "当前进程有 VELA_PROFILE 覆盖，请清除后再启动语音球。"
    body.addWidget(QLabel(note))
    save = button("保存选择", commit)
    save.setObjectName("save")
    body.addWidget(row(button("取消", win.reject), save))
    try:
        populate(cfg.selected(environment=False))
    except (ValueError, OSError):
        populate(cfg.preset("starter"))
    return win


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["doctor", "use", "list", "probe", "gui"], nargs="?", default="gui")
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    if args.action == "gui":
        from PySide6.QtWidgets import QApplication
        app = QApplication(sys.argv)
        dialog().exec()
        return
    if args.action == "list":
        print(*model_ids(args.name or cfg.selected()["url"]), sep="\n")
        return
    if args.action == "use":
        s = cfg.preset(args.name)
        check(s)
        cfg.save(s)
        print("Saved for next launch:", args.name)
        return
    s = cfg.selected()
    print("Library:", cfg.library())
    print("Selection:", s["chat"], s["asr"], s["voice"])
    check(s)
    print("Required files found.")
    if args.action == "probe":
        from bench_voice import main as replay
        replay(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(str(exc))
