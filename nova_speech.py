"""Local speech playback using installed Windows speech voices."""
import base64
import sys
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QComboBox, QMessageBox, QCheckBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

SCRIPT = """
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$text = [Console]::In.ReadToEnd()
$speech = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try { $speech.Speak($text) } finally { $speech.Dispose() }
"""


class SpeakDialog(QDialog):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("NOVA Read Aloud")
        self.resize(500, 320)
        self.cloud_worker = None
        self.cloud_approved = False
        self.closing = False
        self.process = QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(lambda _: self.status.setText(self.process.errorString()))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Read text through the Windows speech voice on this computer."))
        row = QHBoxLayout()
        self.provider = QComboBox()
        self.provider.addItems(["Windows voice", "ElevenLabs voice"])
        row.addWidget(self.provider)
        setup = QPushButton("Configure cloud voice")
        setup.clicked.connect(self.configure_cloud)
        row.addWidget(setup)
        layout.addLayout(row)
        self.auto = QCheckBox("Read new NOVA answers automatically")
        self.auto.setToolTip("Audio plays on the Windows default output and may be captured by system audio.")
        layout.addWidget(self.auto)
        self.text = QPlainTextEdit(text[:6000])
        layout.addWidget(self.text)
        row = QHBoxLayout()
        self.play = QPushButton("Speak")
        self.play.clicked.connect(self.speak)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.stop_speech)
        row.addWidget(self.play)
        row.addWidget(self.stop)
        layout.addLayout(row)
        self.status = QLabel("Ready")
        layout.addWidget(self.status)

    def configure_cloud(self):
        from nova_cloud_voice_dialog import CloudVoiceSetup
        CloudVoiceSetup(self).exec()

    def stop_speech(self):
        if self.cloud_worker:
            self.cloud_worker.stop.set()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def speak(self):
        self.speak_text(self.text.toPlainText())

    def speak_text(self, text):
        text = text.strip()[:6000]
        if not text or self.cloud_worker or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        if self.provider.currentIndex() == 1:
            from nova_cloud_voice import api_key, saved_voice
            from nova_cloud_voice_dialog import CloudSpeechThread
            try:
                api_key()
                voice = saved_voice()
                if not voice:
                    raise ValueError("Configure and save an ElevenLabs voice ID first")
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            if not self.cloud_approved:
                answer = QMessageBox.question(
                    self, "Send text to ElevenLabs",
                    "Allow NOVA to send speech text to ElevenLabs for this session? "
                    "Requests may use paid credits. Audio plays on the default output.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                self.cloud_approved = True
            self.cloud_worker = CloudSpeechThread(text, voice, self)
            self.cloud_worker.error.connect(self.status.setText)
            self.cloud_worker.finished.connect(self.cloud_finished)
            self.play.setEnabled(False)
            self.status.setText("Generating speech...")
            self.cloud_worker.start()
            return
        if sys.platform != "win32":
            self.status.setText("Windows speech is unavailable on this platform.")
            return
        encoded = base64.b64encode(SCRIPT.encode("utf-16le")).decode()
        self.process.start("powershell.exe", ["-NoProfile", "-NonInteractive", "-EncodedCommand", encoded])
        if self.process.waitForStarted(3000):
            self.process.write(text.encode("utf-8"))
            self.process.closeWriteChannel()
            self.status.setText("Speaking")
            self.play.setEnabled(False)

    def cloud_finished(self):
        worker = self.cloud_worker
        self.cloud_worker = None
        worker.deleteLater()
        self.play.setEnabled(True)
        if self.closing:
            self.close()

    def finished(self, code, _status):
        self.play.setEnabled(True)
        self.status.setText("Ready" if code == 0 else "Speech stopped or failed")

    def closeEvent(self, event):
        self.auto.setChecked(False)
        self.cloud_approved = False
        if self.cloud_worker:
            self.closing = True
            self.cloud_worker.stop.set()
            event.ignore()
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1500)
        super().closeEvent(event)
