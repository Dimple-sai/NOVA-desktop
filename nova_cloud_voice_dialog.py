"""Optional cloud voice setup and playback workers."""
import threading
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)
from nova_cloud_voice import create_voice, save_voice, saved_voice, synthesize, valid_voice_id


class CreateVoiceThread(QThread):
    result = Signal(str, str)

    def __init__(self, name, path, parent=None):
        super().__init__(parent)
        self.name, self.path = name, path

    def run(self):
        try:
            self.result.emit(create_voice(self.name, self.path), "")
        except Exception as exc:
            self.result.emit("", str(exc))


class CloudSpeechThread(QThread):
    error = Signal(str)

    def __init__(self, text, voice, parent=None):
        super().__init__(parent)
        self.text, self.voice = text, voice
        self.stop = threading.Event()

    def run(self):
        try:
            import sounddevice as sd
            audio = synthesize(self.text, self.voice)
            if self.stop.is_set():
                return
            with sd.RawOutputStream(samplerate=16000, channels=1, dtype="int16") as stream:
                for i in range(0, len(audio), 3200):
                    if self.stop.is_set():
                        break
                    stream.write(audio[i:i + 3200])
        except Exception as exc:
            self.error.emit(str(exc))


class CloudVoiceSetup(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ElevenLabs voice setup")
        self.worker = None
        self.sample = ""
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Optional cloud voice. Set ELEVENLABS_API_KEY in your local .env file."))
        layout.addWidget(QLabel("Use an existing voice ID or create a clone of your own voice."))
        self.voice = QLineEdit(saved_voice())
        self.voice.setPlaceholderText("Voice ID")
        layout.addWidget(self.voice)
        save = QPushButton("Save voice ID")
        save.clicked.connect(self.save)
        layout.addWidget(save)
        row = QHBoxLayout()
        self.name = QLineEdit("My voice")
        row.addWidget(self.name)
        self.choose = QPushButton("Choose audio sample")
        self.choose.clicked.connect(self.choose_sample)
        row.addWidget(self.choose)
        layout.addLayout(row)
        self.create = QPushButton("Create voice clone on ElevenLabs")
        self.create.clicked.connect(self.create_clone)
        layout.addWidget(self.create)
        self.status = QLabel("No sample selected")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def choose_sample(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose your voice sample", "",
                                               "Audio (*.wav *.mp3 *.m4a *.ogg *.flac)")
        if path:
            self.sample = path
            from pathlib import Path
            self.status.setText(Path(path).name)

    def save(self):
        try:
            save_voice(self.voice.text())
            self.status.setText("Voice ID saved locally")
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))

    def create_clone(self):
        if self.worker or not self.sample or not self.name.text().strip():
            return
        answer = QMessageBox.question(
            self, "Upload voice sample",
            "Upload this audio sample to ElevenLabs to create a voice clone? "
            "Confirm that it is your voice or you have the speaker's explicit permission. "
            "The provider may charge for this operation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.worker = CreateVoiceThread(self.name.text().strip(), self.sample, self)
        self.worker.result.connect(self.voice_result)
        self.worker.finished.connect(self.finished_worker)
        self.create.setEnabled(False)
        self.status.setText("Creating voice...")
        self.worker.start()

    def voice_result(self, voice, error):
        if error:
            self.status.setText(error)
        else:
            self.voice.setText(voice)
            self.status.setText("Voice created. Save the voice ID to use it.")

    def finished_worker(self):
        self.worker.deleteLater()
        self.worker = None
        self.create.setEnabled(True)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.status.setText("Wait for the voice creation request to finish.")
            event.ignore()
        else:
            event.accept()
