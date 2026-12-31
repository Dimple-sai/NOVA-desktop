"""Side-by-side model comparison dialog."""
import json
import sys
from pathlib import Path
from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)
from nova_feast import parse_model
from nova_llm import privacy_mode_active


class FeastDialog(QDialog):
    def __init__(self, prompt="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("NOVA AI Feast")
        self.resize(850, 510)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finished_request)
        self.process.errorOccurred.connect(self.process_error)
        self.buffer = ""
        self.panes = {}
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Compare up to seven models. Each selected provider receives your prompt."))
        self.prompt = QLineEdit(prompt)
        self.prompt.setPlaceholderText("Enter a question")
        layout.addWidget(self.prompt)
        layout.addWidget(QLabel("One model per line, using local:model or openrouter:model"))
        self.models = QPlainTextEdit("local:qwen2.5:1.5b")
        self.models.setMaximumHeight(85)
        layout.addWidget(self.models)
        self.run_button = QPushButton("Compare")
        self.run_button.clicked.connect(self.compare)
        layout.addWidget(self.run_button)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.results = QWidget()
        self.columns = QHBoxLayout(self.results)
        scroll.setWidget(self.results)
        layout.addWidget(scroll, 1)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

    def compare(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        prompt = self.prompt.text().strip()
        models = list(dict.fromkeys(x.strip() for x in self.models.toPlainText().splitlines() if x.strip()))
        try:
            if not prompt or not 1 <= len(models) <= 7:
                raise ValueError("Enter a question and one to seven models.")
            for model in models:
                provider, _ = parse_model(model)
                if provider == "openrouter" and privacy_mode_active():
                    raise ValueError("Privacy Mode permits local models only.")
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        while self.columns.count():
            item = self.columns.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.panes = {}
        for model in models:
            panel = QWidget()
            panel.setMinimumWidth(220)
            column = QVBoxLayout(panel)
            title = QLabel(model)
            title.setWordWrap(True)
            column.addWidget(title)
            answer = QPlainTextEdit("Waiting...")
            answer.setReadOnly(True)
            column.addWidget(answer)
            self.columns.addWidget(panel)
            self.panes[model] = answer
        args = ["--prompt", prompt]
        for model in models:
            args.extend(["--model", model])
        if getattr(sys, "frozen", False):
            command = ["--worker", "nova_feast", *args]
        else:
            command = ["-u", str(Path(__file__).with_name("nova_feast.py")), *args]
        self.buffer = ""
        self.message.setText("Waiting for model responses...")
        self.run_button.setEnabled(False)
        self.process.start(sys.executable, command)

    def read_output(self):
        self.buffer += bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            if line.startswith("@NOVA_FEAST "):
                try:
                    result = json.loads(line[len("@NOVA_FEAST "):])
                    pane = self.panes.get(result["model"])
                    if pane:
                        pane.setPlainText(result["answer"])
                except (ValueError, KeyError):
                    continue

    def finished_request(self, code, _status):
        self.read_output()
        self.run_button.setEnabled(True)
        self.message.setText("Comparison complete." if code == 0 else "Comparison failed. Check model configuration.")
        for pane in self.panes.values():
            if pane.toPlainText() == "Waiting...":
                pane.setPlainText("No response received.")

    def process_error(self, _error):
        self.run_button.setEnabled(True)
        self.message.setText(self.process.errorString())

    def done(self, result):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        super().done(result)
