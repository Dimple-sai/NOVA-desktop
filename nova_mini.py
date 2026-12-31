"""Compact, visible copilot window for the active NOVA session."""
from PySide6.QtCore import Qt, QTimer, QProcess
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout
from nova_privacy import set_window_capture_excluded


class MiniCopilot(QDialog):
    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.owner = owner
        self.setWindowTitle("LLM Copilot")
        self.setWindowIcon(owner.windowIcon())
        self.resize(440, 300)
        self.setStyleSheet("""
            QDialog { background: #08251e; color: #e7f7ed; }
            QLabel { color: #e7f7ed; }
            QPushButton, QLineEdit, QPlainTextEdit {
                background: #103b2d; color: #e7f7ed; border: 1px solid #286c50;
                border-radius: 8px; padding: 8px;
            }
            QPushButton#listenAction { background: #4be895; color: #04251a; font-weight: 700; }
        """)
        self.capture_exclusion_active = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        self.status = QLabel("LLM Copilot · Ready")
        self.status.setStyleSheet("font-size: 14pt; font-weight: 700;")
        layout.addWidget(self.status)
        hint = QLabel("Space to start, pause or resume when this window is focused")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        mode_row = QHBoxLayout()
        self.mode = QPushButton("Mode: Automatic" if owner.auto_answer.isChecked() else "Mode: Manual")
        self.mode.clicked.connect(self.change_mode)
        mode_row.addWidget(self.mode)
        layout.addLayout(mode_row)
        row = QHBoxLayout()
        self.listen_button = QPushButton("Start listening")
        self.listen_button.setObjectName("listenAction")
        self.listen_button.setProperty("novaListeningControl", True)
        self.listen_button.clicked.connect(owner.toggle_listening_shortcut)
        row.addWidget(self.listen_button, 1)
        for label, action in [("Stop", owner.stop_session), ("Dashboard", self.show_dashboard)]:
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        layout.addLayout(row)
        self.answer = QPlainTextEdit()
        self.answer.setReadOnly(True)
        self.answer.setPlaceholderText("Answers appear here")
        layout.addWidget(self.answer, 1)
        row = QHBoxLayout()
        self.question = QLineEdit()
        self.question.setPlaceholderText("Ask LLM")
        self.question.returnPressed.connect(self.ask)
        row.addWidget(self.question, 1)
        ask = QPushButton("Ask")
        ask.clicked.connect(self.ask)
        row.addWidget(ask)
        layout.addLayout(row)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.refresh_capture_exclusion)

    def refresh_capture_exclusion(self):
        if not self.isVisible():
            return
        enabled = bool(self.owner.privacy_settings["exclude_from_capture"])
        success, detail = set_window_capture_excluded(int(self.winId()), enabled)
        self.capture_exclusion_active = enabled and success
        if enabled and not success:
            self.status.setToolTip(f"Hide Mode unavailable: {detail}")
        else:
            self.status.setToolTip("Hide Mode enabled" if enabled else "Hide Mode disabled")

    def change_mode(self):
        if self.owner.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setToolTip("Stop the session to change response mode.")
            return
        self.owner.auto_answer.setChecked(not self.owner.auto_answer.isChecked())
        self.refresh_mode()

    def refresh_mode(self):
        self.mode.setText("Mode: Automatic" if self.owner.auto_answer.isChecked() else "Mode: Manual")

    def ask(self):
        text = self.question.text().strip()
        if text:
            self.owner.question.setText(text)
            self.owner.send_question()
            self.question.clear()

    def show_dashboard(self):
        self.owner.show()
        self.owner.raise_()
        self.owner.activateWindow()

    def append_token(self, token):
        self.answer.moveCursor(self.answer.textCursor().MoveOperation.End)
        self.answer.insertPlainText(token)

    def set_listening(self, listening):
        session = self.owner.process_mode == "session" and self.owner.process.state() == QProcess.ProcessState.Running
        self.status.setText("LLM Copilot · Listening" if listening else
                            "LLM Copilot · Paused" if session else "LLM Copilot · Ready")
        self.listen_button.setText("Pause" if listening else "Resume" if session else "Start listening")
