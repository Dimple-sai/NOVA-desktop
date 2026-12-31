"""Explicit LAN screen sharing with optional host-approved input."""
import base64
import json
import queue
import socket
import sys
import ctypes
from PySide6.QtCore import QBuffer, QIODevice, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout,
)
from nova_share_dialog import ShareThread


class ScreenView(QLabel):
    def __init__(self, on_click):
        super().__init__("No screen received")
        self.on_click = on_click
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(500, 280)
        self.original = QPixmap()

    def display(self, data):
        pixmap = QPixmap()
        if pixmap.loadFromData(data, "JPEG"):
            self.original = pixmap
            self.refresh()

    def refresh(self):
        if not self.original.isNull():
            self.setPixmap(self.original.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.original.isNull():
            return
        pix = self.pixmap()
        if not pix or pix.isNull():
            return
        x = (event.position().x() - (self.width() - pix.width()) / 2) / pix.width()
        y = (event.position().y() - (self.height() - pix.height()) / 2) / pix.height()
        if 0 <= x < 1 and 0 <= y < 1:
            self.on_click(x, y)


class RemoteDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("NOVA Remote Desktop - LAN")
        self.resize(780, 580)
        self.worker = None
        self.mode = ""
        self.connected = False
        self.invite = ""
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Share the primary screen over your private network. The viewer also needs NOVA."))
        row = QHBoxLayout()
        self.ip = QLineEdit()
        try:
            ips = socket.gethostbyname_ex(socket.gethostname())[2]
            self.ip.setText(next((ip for ip in ips if not ip.startswith("127.")), "127.0.0.1"))
        except OSError:
            self.ip.setText("127.0.0.1")
        row.addWidget(QLabel("Host IPv4"))
        row.addWidget(self.ip)
        self.host = QPushButton("Share my screen")
        self.host.clicked.connect(self.start_host)
        row.addWidget(self.host)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText("Paste invitation")
        row.addWidget(self.code)
        self.join = QPushButton("View screen")
        self.join.clicked.connect(lambda: self.start("join", self.code.text().strip()))
        row.addWidget(self.join)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.copy = QPushButton("Copy invitation")
        self.copy.setEnabled(False)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.invite))
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.clicked.connect(self.disconnect)
        self.disconnect_button.setEnabled(False)
        row.addWidget(self.copy)
        row.addWidget(self.disconnect_button)
        layout.addLayout(row)
        self.control = QCheckBox("Allow the connected viewer to click and type on my computer")
        self.control.setChecked(False)
        layout.addWidget(self.control)
        self.view = ScreenView(self.send_click)
        layout.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.text = QLineEdit()
        self.text.setPlaceholderText("Text to send to the focused app")
        row.addWidget(self.text)
        send = QPushButton("Send text")
        send.clicked.connect(self.send_text)
        row.addWidget(send)
        layout.addLayout(row)
        self.status = QLabel("Disconnected")
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.capture)

    def start_host(self):
        if QMessageBox.question(self, "Share screen",
            "Share your entire primary screen with the person who receives your invitation? "
            "Control remains disabled unless you explicitly allow it.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.start("host", self.ip.text().strip())

    def start(self, mode, address):
        if self.worker or not address:
            return
        self.mode = mode
        self.worker = ShareThread(mode, address, self)
        self.worker.event.connect(self.handle)
        self.worker.finished.connect(self.finished)
        self.host.setEnabled(False)
        self.join.setEnabled(False)
        self.disconnect_button.setEnabled(True)
        self.worker.start()

    def handle(self, kind, value):
        if kind == "invite":
            self.invite = value
            self.copy.setEnabled(True)
        elif kind == "status":
            self.status.setText(value)
            self.connected = value == "Connected"
            if self.connected and self.mode == "host":
                self.timer.start()
        elif kind == "error":
            self.status.setText("Connection error: " + value)
        elif kind in {"screen", "input"}:
            try:
                data = json.loads(value)
                if kind == "screen" and self.mode == "join":
                    self.view.display(base64.b64decode(data["data"], validate=True))
                elif kind == "input" and self.mode == "host" and self.connected and self.control.isChecked():
                    self.apply_input(data)
            except (ValueError, KeyError, OSError, TypeError) as exc:
                self.status.setText("Invalid remote data: " + str(exc))

    def capture(self):
        if not self.worker or not self.connected or self.mode != "host" or not self.worker.outgoing.empty():
            return
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        pix = screen.grabWindow(0)
        if pix.isNull():
            self.status.setText("Screen capture unavailable")
            return
        pix = pix.scaledToWidth(800, Qt.TransformationMode.SmoothTransformation)
        for quality in (45, 30, 15):
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if not pix.save(buf, "JPEG", quality):
                continue
            data = bytes(buf.data())
            if len(data) <= 45000:
                try:
                    self.worker.outgoing.put_nowait({"type": "screen", "data": base64.b64encode(data).decode()})
                except queue.Full:
                    pass
                return

    def send_click(self, x, y):
        self.send_input({"type": "input", "action": "click", "x": x, "y": y})

    def send_text(self):
        text = self.text.text()[:500]
        if text and self.send_input({"type": "input", "action": "text", "text": text}):
            self.text.clear()

    def send_input(self, data):
        if self.mode != "join" or not self.connected or not self.worker:
            return False
        try:
            self.worker.outgoing.put_nowait(data)
            return True
        except queue.Full:
            return False

    def apply_input(self, data):
        if sys.platform != "win32":
            return
        if data.get("action") == "click":
            x, y = float(data["x"]), float(data["y"])
            if not (0 <= x < 1 and 0 <= y < 1):
                return
            user32 = ctypes.windll.user32
            width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            if user32.SetCursorPos(int(x * width), int(y * height)):
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
        elif data.get("action") == "text" and isinstance(data.get("text"), str):
            # Reuse NOVA's Unicode key sender, excluding control characters.
            text = "".join(c for c in data["text"][:500] if c.isprintable())
            for char in text:
                encoded = char.encode("utf-16le")
                for offset in range(0, len(encoded), 2):
                    unit = int.from_bytes(encoded[offset:offset + 2], "little")
                    self.owner._send_key(scan=unit, flags=4)
                    self.owner._send_key(scan=unit, flags=6)

    def disconnect(self):
        self.timer.stop()
        self.control.setChecked(False)
        self.connected = False
        if self.worker:
            self.worker.stop_event.set()
            self.status.setText("Disconnecting")

    def finished(self):
        self.timer.stop()
        worker = self.worker
        self.worker = None
        if worker:
            worker.deleteLater()
        self.connected = False
        self.control.setChecked(False)
        self.copy.setEnabled(False)
        self.host.setEnabled(True)
        self.join.setEnabled(True)
        self.disconnect_button.setEnabled(False)
        self.invite = ""
        self.view.original = QPixmap()
        self.view.clear()
        if not self.status.text().startswith("Connection error"):
            self.status.setText("Disconnected")

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.disconnect()
            event.ignore()
            self.worker.finished.connect(self.close)
            return
        event.accept()
