"""Small, green-themed dialogs for session mode and reusable profiles."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nova_profiles import get_profile, list_profiles, save_profile


DOCUMENT_FILTER = "Documents (*.txt *.md *.rst *.csv *.pdf *.docx)"


def apply_dialog_style(dialog: QDialog) -> None:
    dialog.setStyleSheet(
        """
        QDialog { background: #041b17; color: #eef8f3; font: 10pt 'Segoe UI'; }
        QLabel { color: #d9eee3; }
        QLineEdit, QComboBox, QTextEdit, QListWidget {
            background: #06251d; color: #eef8f3; border: 1px solid #23644c;
            border-radius: 8px; padding: 7px;
        }
        QPushButton {
            background: #103b2d; color: #eaf8f0; border: 1px solid #286c50;
            border-radius: 8px; padding: 7px 12px;
        }
        QPushButton:hover { background: #15583d; }
        QPushButton#primaryButton { background: #4be895; color: #04251a; border: 0; font-weight: 700; }
        QPushButton:disabled { color: #758d81; background: #0a281f; }
        """
    )


class ProfileEditorDialog(QDialog):
    def __init__(self, profile: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("LLM Profile")
        self.setMinimumSize(480, 360)
        self.resize(620, 620)
        self.profile = profile or {}
        self.saved_profile_id: int | None = self.profile.get("id")
        outer = QVBoxLayout(self)
        intro = QLabel("Save the context LLM should use for this kind of session.")
        intro.setWordWrap(True)
        outer.addWidget(intro)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.name = QLineEdit(str(self.profile.get("name", "")))
        self.purpose = QComboBox()
        for label, value in (
            ("Interview practice", "interview practice"),
            ("Meeting", "meeting"),
            ("Client call", "client call"),
            ("Custom", "custom"),
        ):
            self.purpose.addItem(label, value)
        self._select_data(self.purpose, self.profile.get("purpose", "custom"))
        self.language = QComboBox()
        for label, value in (
            ("Auto-detect", "auto"), ("English", "en"), ("Hindi", "hi"),
            ("Spanish", "es"), ("French", "fr"), ("German", "de"),
            ("Japanese", "ja"), ("Portuguese", "pt"), ("Italian", "it"),
        ):
            self.language.addItem(label, value)
        self._select_data(self.language, self.profile.get("language", "auto"))
        form.addRow("Profile name", self.name)
        form.addRow("Session purpose", self.purpose)
        form.addRow("Preferred language", self.language)

        resume_row = QHBoxLayout()
        self.resume_path = QLineEdit(str(self.profile.get("resume_path", "")))
        self.resume_path.setPlaceholderText("Optional resume file")
        resume_browse = QPushButton("Browse...")
        resume_browse.clicked.connect(self.choose_resume)
        resume_row.addWidget(self.resume_path, 1)
        resume_row.addWidget(resume_browse)
        resume_widget = QVBoxLayout()
        resume_widget.addLayout(resume_row)
        self.resume_extract_status = QLabel(self._document_status(self.resume_path.text()))
        self.resume_extract_status.setWordWrap(True)
        resume_widget.addWidget(self.resume_extract_status)
        form.addRow("Resume", resume_widget)

        self.job_description = QTextEdit()
        self.job_description.setMaximumHeight(105)
        self.job_description.setPlainText(str(self.profile.get("job_description", "")))
        form.addRow("Job description", self.job_description)

        documents_widget = QVBoxLayout()
        self.supporting_documents = QListWidget()
        self.supporting_documents.addItems(
            [str(path) for path in self.profile.get("supporting_documents", [])]
        )
        document_buttons = QHBoxLayout()
        add_document = QPushButton("Add documents...")
        add_document.clicked.connect(self.add_documents)
        remove_document = QPushButton("Remove selected")
        remove_document.clicked.connect(self.remove_document)
        document_buttons.addWidget(add_document)
        document_buttons.addWidget(remove_document)
        document_buttons.addStretch(1)
        documents_widget.addWidget(self.supporting_documents)
        documents_widget.addLayout(document_buttons)
        form.addRow("Supporting documents", documents_widget)

        self.instructions = QTextEdit()
        self.instructions.setMaximumHeight(90)
        self.instructions.setPlainText(str(self.profile.get("instructions", "")))
        form.addRow("Custom AI instructions", self.instructions)
        self.screenshot_instructions = QTextEdit()
        self.screenshot_instructions.setMaximumHeight(75)
        self.screenshot_instructions.setPlainText(
            str(self.profile.get("screenshot_instructions", ""))
        )
        form.addRow("Screenshot instructions", self.screenshot_instructions)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        contents = QWidget()
        contents.setLayout(form)
        scroll.setWidget(contents)
        outer.addWidget(scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primaryButton")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        apply_dialog_style(self)

    @staticmethod
    def _select_data(combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    @staticmethod
    def _document_status(value: str) -> str:
        if not value:
            return "Supported: TXT, Markdown, PDF and DOCX"
        return f"Selected: {Path(value).name}"

    def choose_resume(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose resume", "", DOCUMENT_FILTER)
        if path:
            self.resume_path.setText(path)
            self.resume_extract_status.setText(self._document_status(path))

    def add_documents(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose supporting documents", "", DOCUMENT_FILTER)
        known = {self.supporting_documents.item(index).text() for index in range(self.supporting_documents.count())}
        for path in paths:
            if path not in known:
                self.supporting_documents.addItem(path)

    def remove_document(self) -> None:
        row = self.supporting_documents.currentRow()
        if row >= 0:
            self.supporting_documents.takeItem(row)

    def save(self) -> None:
        profile = {
            **self.profile,
            "name": self.name.text().strip(),
            "purpose": self.purpose.currentData(),
            "language": self.language.currentData(),
            "resume_path": self.resume_path.text().strip(),
            "job_description": self.job_description.toPlainText(),
            "supporting_documents": [
                self.supporting_documents.item(index).text()
                for index in range(self.supporting_documents.count())
            ],
            "instructions": self.instructions.toPlainText(),
            "screenshot_instructions": self.screenshot_instructions.toPlainText(),
        }
        try:
            self.saved_profile_id = save_profile(profile)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not save profile", str(exc))
            return
        self.accept()


class SessionSetupDialog(QDialog):
    def __init__(self, default_response_mode: str = "manual", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Start LLM Session")
        self.setMinimumWidth(480)
        self._profiles: list[dict] = []
        self._selected_profile: dict | None = None
        outer = QVBoxLayout(self)
        heading = QLabel("Session setup")
        heading.setStyleSheet("font-size: 16pt; font-weight: 700; color: #62e8a0;")
        subheading = QLabel("Choose a saved profile and how LLM should respond.")
        subheading.setWordWrap(True)
        outer.addWidget(heading)
        outer.addWidget(subheading)

        form = QFormLayout()
        self.profile_combo = QComboBox()
        form.addRow("Profile", self.profile_combo)
        profile_actions = QHBoxLayout()
        self.configure_button = QPushButton("Configure profile...")
        self.configure_button.clicked.connect(self.configure_profile)
        profile_actions.addWidget(self.configure_button)
        profile_actions.addStretch(1)
        form.addRow("", profile_actions)
        self.response_mode = QComboBox()
        self.response_mode.addItem("Manual - answer when I ask", "manual")
        self.response_mode.addItem("Automatic - answer detected questions", "automatic")
        mode_index = self.response_mode.findData(default_response_mode)
        if mode_index >= 0:
            self.response_mode.setCurrentIndex(mode_index)
        form.addRow("Response mode", self.response_mode)
        self.record_audio = QCheckBox("Save encrypted audio for replay")
        self.record_audio.setChecked(False)
        form.addRow("Session audio", self.record_audio)
        outer.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start_button = buttons.addButton("Start Session", QDialogButtonBox.ButtonRole.AcceptRole)
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.profile_combo.currentIndexChanged.connect(self.update_profile_summary)
        apply_dialog_style(self)
        self.refresh_profiles()

    def refresh_profiles(self, select_id: int | None = None) -> None:
        self._profiles = list_profiles()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem("No profile", None)
        for profile in self._profiles:
            self.profile_combo.addItem(f"{profile['name']} - {profile['purpose']}", profile["id"])
        index = self.profile_combo.findData(select_id) if select_id else 0
        self.profile_combo.setCurrentIndex(max(index, 0))
        self.profile_combo.blockSignals(False)
        self.update_profile_summary()

    def update_profile_summary(self) -> None:
        profile_id = self.profile_combo.currentData()
        self._selected_profile = get_profile(profile_id) if profile_id else None
        if self._selected_profile:
            profile = self._selected_profile
            self.configure_button.setText(f"Edit {profile['name']}...")
            self.start_button.setEnabled(True)
        else:
            self.configure_button.setText("Create a profile...")
            self.start_button.setEnabled(True)

    def configure_profile(self) -> None:
        editor = ProfileEditorDialog(self._selected_profile, self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self.refresh_profiles(editor.saved_profile_id)

    def selected_profile_id(self) -> int | None:
        value = self.profile_combo.currentData()
        return int(value) if value is not None else None

    def response_mode_value(self) -> str:
        return str(self.response_mode.currentData())
