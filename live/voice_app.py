"""A single floating, microphone-opt-in voice orb."""
import math
import queue
import sys
import time

import local_env
from PySide6.QtCore import Qt, QTimer, QLockFile
from PySide6.QtGui import QShortcut, QKeySequence, QPainter
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QWidget
from voice_session import VoiceSession
from voice_orb import draw


class Window(QWidget):
    def __init__(self, session):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("VelaDialogue")
        self.setAccessibleName("语音对话，单击或空格开关麦克风，右键退出")
        self.setFixedSize(304, 304)
        self.session = session
        self.mode = "loading"
        self.ready = False
        self.phase = self.energy = self.hover = 0.
        self.press = None
        self.dragged = False
        self.last = time.perf_counter()
        self.error_until = 0.
        self.shortcut = QShortcut(QKeySequence("Escape"), self)
        self.shortcut.activated.connect(self.interrupt)
        self.shortcut.setEnabled(bool(session.interruptions))
        self.space = QShortcut(QKeySequence("Space"), self)
        self.space.setAutoRepeat(False)
        self.space.activated.connect(self.toggle)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(48)
        self.animation = QTimer(self)
        self.animation.timeout.connect(self.animate)
        self.animation.start(50)
        self.setCursor(Qt.BusyCursor)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            draw(painter, self.size(), self.phase, self.mode, self.energy, self.hover)

    def animate(self):
        now = time.perf_counter()
        dt = min(now-self.last, .15)
        self.last = now
        if self.isMinimized() or not self.isVisible():
            return
        self.hover += (float(self.underMouse() and self.ready) - self.hover)*.25
        audio = self.session.audio
        level = 0.
        if audio is not None and self.mode == "listen":
            level = audio.input_level * 4
        elif audio is not None and self.mode == "speak":
            level = audio.output_level * 1.8
        target = min(1., math.sqrt(level))
        self.energy += (target-self.energy)*(1-math.exp(-dt*(22 if target>self.energy else 6)))
        self.phase += dt*({"idle":.47, "think":1.8, "error":.35}.get(self.mode, 1.) + self.energy*1.8)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.close()
        elif event.button() == Qt.LeftButton:
            self.press = event.globalPosition().toPoint()
            self.origin = self.pos()
            self.dragged = False

    def mouseMoveEvent(self, event):
        if self.press is not None:
            delta = event.globalPosition().toPoint()-self.press
            if self.dragged or delta.manhattanLength() >= QApplication.startDragDistance():
                self.dragged = True
                self.move(self.origin+delta)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.press is not None:
            self.press = None
            if not self.dragged:
                self.toggle()

    def toggle(self):
        if not self.ready:
            return
        if self.session.audio:
            self.end()
            return
        try:
            self.session.start()
        except Exception:
            self.fault()
            return
        self.mode = "listen"
        self.timer.setInterval(12)
        self.animation.setInterval(33)

    def end(self):
        self.session.disconnect()
        self.timer.setInterval(50)
        self.animation.setInterval(66)
        self.mode = "idle"

    def interrupt(self):
        if self.session.interruptions and self.session.audio and self.session.busy:
            self.session.cancel()
            self.mode = "listen"

    def fault(self):
        self.error_until = time.perf_counter()+2
        self.mode = "error"

    def tick(self):
        s = self.session
        try:
            s.tick()
        except Exception:
            self.end()
            self.fault()
        if self.mode == "error" and self.ready and time.perf_counter() >= self.error_until:
            self.mode = "listen" if s.audio else "idle"
        while True:
            try:
                kind, value = s.bus.get_nowait()
            except queue.Empty:
                return
            if kind == "ready":
                self.ready = True
                self.mode = "idle"
                self.setCursor(Qt.PointingHandCursor)
                self.animation.setInterval(66)
            elif kind == "state" and s.audio:
                if value == "overrun":
                    self.fault()
                elif value in ("listen", "think", "speak"):
                    self.mode = value
            elif kind == "failed" and value[0] == s.epoch:
                s.cancel("failed")
                self.fault()
            elif kind == "fatal":
                self.ready = False
                self.setCursor(Qt.ArrowCursor)
                self.fault()
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "加载失败 · Models.cmd 可重新选择模型", str(value)[:800])
                self.close()
                return
            elif kind == "log_error":
                self.fault()

    def closeEvent(self, event):
        self.timer.stop()
        self.animation.stop()
        self.session.close()
        event.accept()


def main():
    app = QApplication(sys.argv)
    # The lock owns the local inference worker. The pipe only raises the window.
    lock = QLockFile(str(local_env.tools / "dialogue.lock"))
    lock.setStaleLockTime(0)
    pipe = "VelaDialogue-voice-local"
    if not lock.tryLock(0):
        existing = QLocalSocket()
        existing.connectToServer(pipe)
        if existing.waitForConnected(1000):
            existing.disconnectFromServer()
            return 0
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(None, "VelaDialogue", "请检查是否已启动对话窗口，或稍后重试。")
        return 1
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(pipe)
    try:
        window = Window(VoiceSession())
    except (OSError, ValueError) as exc:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(None, "本地配置读取失败", str(exc))
        server.close()
        lock.unlock()
        return 1

    def activate():
        while server.hasPendingConnections():
            client = server.nextPendingConnection()
            client.close()
            client.deleteLater()
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(activate)
    window.show()
    try:
        return app.exec()
    finally:
        server.close()
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
