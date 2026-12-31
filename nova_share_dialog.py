"""Modeless, opt-in LAN collaboration window."""
import base64
import json
import queue
import socket
import threading
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)
from nova_share import serve_or_join


class ShareThread(QThread):
    event = Signal(str, str)

    def __init__(self, mode, address, parent=None):
        super().__init__(parent)
        self.mode, self.address = mode, address
        self.outgoing = queue.Queue(maxsize=100)
        self.stop_event = threading.Event()

    def run(self):
        serve_or_join(self.mode, self.address, self.outgoing, self.stop_event, self.event.emit)


class AudioReceiver(QThread):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.blocks = queue.Queue(maxsize=30)
        self.stop = threading.Event()

    def run(self):
        try:
            import sounddevice as sd
            with sd.RawOutputStream(samplerate=16000, channels=1, dtype="int16") as stream:
                while not self.stop.is_set():
                    try:
                        block = self.blocks.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    stream.write(block)
        except Exception:
            return


class ShareDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("NOVA Friend Session")
        self.resize(620, 490)
        self.worker = None
        self.connected = False
        self.invite = ""
        self.last_transcript = ""
        self.audio_receiver = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Connect two NOVA instances on the same private network. Share invitations privately."))
        self.host_ip = QLineEdit()
        try:
            candidates = socket.gethostbyname_ex(socket.gethostname())[2]
            self.host_ip.setText(next((ip for ip in candidates if not ip.startswith("127.")), "127.0.0.1"))
        except OSError:
            self.host_ip.setText("127.0.0.1")
        row = QHBoxLayout()
        row.addWidget(QLabel("Host IPv4"))
        row.addWidget(self.host_ip)
        self.host_button = QPushButton("Host")
        self.host_button.clicked.connect(lambda: self.start("host", self.host_ip.text().strip()))
        row.addWidget(self.host_button)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.join_code = QLineEdit()
        self.join_code.setPlaceholderText("Paste invitation")
        row.addWidget(self.join_code)
        self.join_button = QPushButton("Join")
        self.join_button.clicked.connect(lambda: self.start("join", self.join_code.text().strip()))
        row.addWidget(self.join_button)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.copy_button = QPushButton("Copy invitation")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.invite))
        row.addWidget(self.copy_button)
        self.stop_button = QPushButton("Disconnect")
        self.stop_button.clicked.connect(self.disconnect)
        self.stop_button.setEnabled(False)
        row.addWidget(self.stop_button)
        layout.addLayout(row)
        self.share_transcript = QCheckBox("Share new transcript text with my connected friend")
        self.share_transcript.setChecked(False)
        layout.addWidget(self.share_transcript)
        self.share_audio = QCheckBox("Share live session audio with my friend")
        self.share_audio.setChecked(False)
        self.share_audio.toggled.connect(self.audio_changed)
        layout.addWidget(self.share_audio)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.message = QLineEdit()
        self.message.setPlaceholderText("Message your friend")
        self.message.returnPressed.connect(self.send_message)
        row.addWidget(self.message)
        send = QPushButton("Send")
        send.clicked.connect(self.send_message)
        row.addWidget(send)
        layout.addLayout(row)
        self.status = QLabel("Disconnected")
        layout.addWidget(self.status)

    def start(self, mode, address):
        if self.worker or not address:
            return
        self.worker = ShareThread(mode, address, self)
        self.worker.event.connect(self.handle_event)
        self.worker.finished.connect(self.finished)
        self.host_button.setEnabled(False)
        self.join_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.worker.start()

    def handle_event(self, kind, value):
        if kind == "invite":
            self.invite = value
            self.copy_button.setEnabled(True)
        elif kind == "status":
            self.status.setText(value)
            self.connected = value == "Connected"
            if self.connected and self.share_audio.isChecked():
                self.audio_changed(True)
        elif kind == "message":
            self.log.appendPlainText("Friend: " + value)
        elif kind == "audio" and self.connected:
            try:
                payload = json.loads(value)
                block = base64.b64decode(payload["data"], validate=True)
                if len(block) > 32000 or len(block) % 2:
                    return
                if self.audio_receiver is None:
                    self.audio_receiver = AudioReceiver(self)
                    self.audio_receiver.start()
                self.audio_receiver.blocks.put_nowait(block)
            except (ValueError, KeyError, queue.Full):
                pass
        elif kind == "error":
            self.status.setText("Connection error: " + value)

    def audio_changed(self, enabled):
        owner = self.parent()
        if owner and hasattr(owner, "set_shared_audio"):
            owner.set_shared_audio(enabled and self.connected)

    def share_audio_block(self, data):
        if self.connected and self.worker and self.share_audio.isChecked():
            try:
                self.worker.outgoing.put_nowait({"type": "audio", "data": data})
            except queue.Full:
                pass

    def finished(self):
        if self.audio_receiver:
            self.audio_receiver.stop.set()
            self.audio_receiver.wait(1500)
            self.audio_receiver.deleteLater()
            self.audio_receiver = None
        worker = self.worker
        self.worker = None
        if worker:
            worker.deleteLater()
        self.connected = False
        self.invite = ""
        self.last_transcript = ""
        self.share_transcript.setChecked(False)
        self.share_audio.setChecked(False)
        self.copy_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.host_button.setEnabled(True)
        self.join_button.setEnabled(True)
        if not self.status.text().startswith("Connection error"):
            self.status.setText("Disconnected")

    def disconnect(self):
        if self.worker:
            self.worker.stop_event.set()
            self.connected = False
            self.status.setText("Disconnecting")

    def send_message(self):
        value = self.message.text().strip()[:16000]
        if not self.connected or not self.worker or not value:
            return
        try:
            self.worker.outgoing.put_nowait(value)
        except queue.Full:
            self.status.setText("Message queue is full")
            return
        self.log.appendPlainText("You: " + value)
        self.message.clear()

    def share_line(self, text):
        if not self.connected or not self.worker or not self.share_transcript.isChecked():
            self.last_transcript = ""
            return
        new = text[len(self.last_transcript):].strip() if self.last_transcript and text.startswith(self.last_transcript) else text
        self.last_transcript = text
        if new:
            try:
                self.worker.outgoing.put_nowait("[Transcript] " + new[:16000])
            except queue.Full:
                self.status.setText("Transcript sharing queue is full")

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.disconnect()
            event.ignore()
            self.worker.finished.connect(self.close)
            return
        event.accept()
