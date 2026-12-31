"""Phase 6 starter: floating Qt overlay for the live NOVA session."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import ctypes
import ctypes.wintypes
from pathlib import Path

from nova_privacy import (
    capture_exclusion_supported,
    cleanup_old_artifacts,
    encrypt_bytes,
    load_settings as load_privacy_settings,
    read_text,
    redact_transcript,
    save_settings as save_privacy_settings,
    set_window_capture_excluded,
    write_protected_text,
)

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtGui import QColor, QCloseEvent, QIcon, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QAbstractButton,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTextEdit,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QMenu,
    QScrollArea,
    QTabWidget,
    QSizePolicy,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)


class WorkerProcess(QProcess):
    """Launch the same worker commands from source or a frozen executable."""
    def setArguments(self, arguments):
        if getattr(sys, "frozen", False) and len(arguments) >= 2 and arguments[0] == "-u":
            arguments = ["--worker", Path(arguments[1]).stem, *arguments[2:]]
        super().setArguments(arguments)


class SnapshotPreview(QLabel):
    """Fit a snapshot to the available space while retaining the original."""
    def __init__(self):
        super().__init__("Take a snapshot to preview it here.")
        self.original = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def set_snapshot(self, pixmap):
        self.original = pixmap
        if pixmap.isNull():
            self.setText("Take a snapshot to preview it here.")
        self.fit_snapshot()

    def fit_snapshot(self):
        if not self.original.isNull():
            self.setPixmap(self.original.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_snapshot()


class DialogStackGuard(QObject):
    """Let modal dialogs receive focus above the floating window on Windows."""
    def __init__(self, overlay):
        super().__init__(overlay)
        self.overlay = overlay

    def set_topmost(self, enabled):
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.wintypes.UINT]
        for window in (self.overlay, self.overlay.mini_dialog):
            if window is not None and window.isVisible():
                user32.SetWindowPos(int(window.winId()), -1 if enabled else -2,
                                    0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def restore_if_clear(self):
        if not any(isinstance(w, QDialog) and w.isVisible() and w.isModal()
                   for w in QApplication.topLevelWidgets()):
            self.set_topmost(True)

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space
                and not event.isAutoRepeat() and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and QApplication.activeModalWidget() is None):
            active = QApplication.activeWindow()
            mini = self.overlay.mini_dialog
            focus = QApplication.focusWidget()
            editing = isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox))
            other_button = isinstance(focus, QAbstractButton) and not self.overlay.is_listening_control(focus)
            if active is not None and active in (self.overlay, mini) and not editing and not other_button:
                self.overlay.toggle_listening_shortcut()
                return True
        if isinstance(watched, QDialog):
            if event.type() == QEvent.Type.Show and watched.isModal():
                self.set_topmost(False)
                QTimer.singleShot(0, lambda w=watched: self.focus_dialog(w))
            elif event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
                QTimer.singleShot(0, self.restore_if_clear)
        return False

    @staticmethod
    def focus_dialog(dialog):
        try:
            if dialog.isVisible():
                dialog.raise_()
                dialog.activateWindow()
        except RuntimeError:
            pass


ROOT = Path(__file__).resolve().parent
SESSION_SCRIPT = ROOT / "nova_session.py"
from nova_paths import DATA_DIR

TRANSCRIPT_FILE = DATA_DIR / "session.txt"
ENCRYPTED_TRANSCRIPT_FILE = DATA_DIR / "session.enc"
HOTKEY_ID = 0x4E4F
PRIVACY_HOTKEY_ID = 0x4E50
WM_HOTKEY = 0x0312


class _HotkeyMessage(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.wintypes.HWND),
        ("message", ctypes.wintypes.UINT),
        ("wParam", ctypes.wintypes.WPARAM),
        ("lParam", ctypes.wintypes.LPARAM),
    ]


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks: dict[int, object]) -> None:
        super().__init__()
        self.callbacks = callbacks

    def nativeEventFilter(self, event_type, message):
        try:
            native_message = ctypes.cast(int(message), ctypes.POINTER(_HotkeyMessage)).contents
        except (TypeError, ValueError, ctypes.ArgumentError):
            return False, 0
        if native_message.message == WM_HOTKEY:
            callback = self.callbacks.get(int(native_message.wParam))
            if callback:
                callback()
                return True, 0
        return False, 0


class DragBar(QFrame):
    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner)
        self._owner = owner
        self._drag_offset = None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self._owner.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._owner.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        event.accept()


class WaveAccent(QWidget):
    """Lightweight green line art used as the copilot banner accent."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(120)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = float(self.width())
        height = float(self.height())
        for index in range(9):
            offset = (index - 4) * height * 0.025
            path = QPainterPath()
            path.moveTo(0, height * 0.62 + offset)
            path.cubicTo(width * 0.25, height * 0.12 + offset,
                         width * 0.30, height * 0.90 + offset,
                         width * 0.53, height * 0.48 + offset)
            path.cubicTo(width * 0.72, height * 0.13 + offset,
                         width * 0.78, height * 0.25 + offset,
                         width, height * 0.42 + offset)
            color = QColor(62, 235, 157, 45 + index * 12)
            painter.setPen(QPen(color, 0.8 if index % 2 else 1.2))
            painter.drawPath(path)
        painter.end()


class GhostTypingDialog(QDialog):
    """Collect user-approved text to type into the active app."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ghost Typing")
        self.setMinimumSize(440, 260)
        layout = QVBoxLayout(self)
        instructions = QLabel(
            "Enter or paste the text here. Click Go, then NOVA will hide for two seconds "
            "and type it character by character into the active window at its current writing cursor."
        )
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self.text_box = QPlainTextEdit()
        self.text_box.setPlaceholderText("Type or paste text to insert in the other window…")
        layout.addWidget(self.text_box, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.go_button = buttons.addButton("Go", QDialogButtonBox.ButtonRole.AcceptRole)
        self.go_button.setObjectName("primaryButton")
        self.go_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setStyleSheet(
            "QDialog { background: #041b17; color: #eef8f3; font: 10pt 'Segoe UI'; }"
            "QLabel { color: #d9eee3; }"
            "QPlainTextEdit { background: #06251d; color: #eef8f3; border: 1px solid #23644c;"
            " border-radius: 8px; padding: 8px; }"
            "QPushButton { background: #103b2d; color: #eaf8f0; border: 1px solid #286c50;"
            " border-radius: 8px; padding: 7px 14px; }"
            "QPushButton#primaryButton { background: #4be895; color: #04251a; border: 0; font-weight: 700; }"
        )


class PrivacySettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Privacy & Security")
        self.setMinimumWidth(460)
        self.setStyleSheet(
            "QDialog { background: #041b17; color: #eef8f3; font: 10pt 'Segoe UI'; }"
            "QLabel { color: #d9eee3; } QCheckBox { color: #e4f4eb; spacing: 8px; }"
            "QSpinBox { background: #041f19; color: #eef8f3; border: 1px solid #23644c;"
            " border-radius: 7px; padding: 5px; }"
            "QPushButton { background: #103b2d; color: #eaf8f0; border: 1px solid #286c50;"
            " border-radius: 8px; padding: 7px 14px; }"
        )
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        intro = QLabel("Choose how LLM handles transcript data and screen capture.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.privacy_mode = QCheckBox("Privacy Mode (local AI only and encrypted local transcripts)")
        self.privacy_mode.setChecked(bool(settings["privacy_mode"]))
        layout.addWidget(self.privacy_mode)
        self.redaction = QCheckBox("Redact email addresses, phone numbers, and token-like secrets")
        self.redaction.setChecked(bool(settings["redact_transcript"]))
        layout.addWidget(self.redaction)
        self.capture_exclusion = QCheckBox("Hide Mode (exclude LLM from supported screen captures)")
        self.capture_exclusion.setChecked(bool(settings["exclude_from_capture"]))
        supported, explanation = capture_exclusion_supported()
        self.capture_exclusion.setEnabled(supported)
        if not supported:
            self.capture_exclusion.setChecked(False)
        layout.addWidget(self.capture_exclusion)
        self.redaction.setEnabled(self.privacy_mode.isChecked())
        self.capture_exclusion.setEnabled(supported)
        self.privacy_mode.toggled.connect(self.redaction.setEnabled)
        support_label = QLabel(explanation)
        support_label.setWordWrap(True)
        layout.addWidget(support_label)
        self.retention = QSpinBox()
        self.retention.setRange(1, 3650)
        self.retention.setSuffix(" days")
        self.retention.setValue(int(settings["retention_days"]))
        layout.addWidget(QLabel("Automatically remove NOVA transcripts, screenshots, captured audio, and generated notes older than:"))
        layout.addWidget(self.retention)
        if sys.platform == "win32":
            shortcut_text = "Ctrl+Shift+H: pause capture, clear visible transcript and responses, and hide NOVA.\nCtrl+G or Ctrl+Alt+G: hide or reopen NOVA."
        else:
            shortcut_text = "Global hide shortcuts are available only on Windows. Use the window controls on this operating system."
        shortcut = QLabel(shortcut_text)
        shortcut.setWordWrap(True)
        layout.addWidget(shortcut)
        limitations = QLabel(
            "Capture exclusion is a Windows feature and is best effort. Some sharing, recording, remote desktop, "
            "GPU overlay, or privileged capture tools may still show NOVA. It does not block screenshots of other apps, "
            "protect audio already captured, or stop a person from recording the display with another device. "
            "Original resume and supporting-document files stay at their current paths and are not encrypted by NOVA."
        )
        limitations.setWordWrap(True)
        layout.addWidget(limitations)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "privacy_mode": self.privacy_mode.isChecked(),
            "redact_transcript": self.redaction.isChecked(),
            "exclude_from_capture": self.capture_exclusion.isChecked(),
            "retention_days": self.retention.value(),
        }


class NovaOverlay(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("LLM")
        self.setWindowIcon(QIcon(str(ROOT / "installer" / "llm.ico")))
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        if available:
            minimum_width = min(900, available.width())
            minimum_height = min(620, available.height())
            width = min(1060, max(minimum_width, round(available.width() * 0.68)))
            height = min(720, max(minimum_height, round(available.height() * 0.72)))
            self.setFixedSize(width, height)
            self.move(available.center().x() - width // 2, available.center().y() - height // 2)
        else:
            self.setFixedSize(1024, 700)
        self.privacy_settings = load_privacy_settings()
        if self.privacy_settings["privacy_mode"]:
            self.transcript_file = ENCRYPTED_TRANSCRIPT_FILE if ENCRYPTED_TRANSCRIPT_FILE.is_file() else TRANSCRIPT_FILE
        else:
            previous_files = [path for path in (TRANSCRIPT_FILE, ENCRYPTED_TRANSCRIPT_FILE) if path.is_file()]
            self.transcript_file = max(previous_files, key=lambda path: path.stat().st_mtime) if previous_files else TRANSCRIPT_FILE
        cleanup_old_artifacts(retention_days=self.privacy_settings["retention_days"])
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self._streaming_answer = False
        self._streamed_answer_chars = 0
        self.process_mode = None
        self.is_paused = False
        self.profile_id: int | None = None
        self._last_session_setup = None
        self.memory_session_id: int | None = None
        self.share_dialog = None
        self.remote_dialog = None
        self.speech_dialog = None
        self.mini_dialog = None
        self._voice_buffer = ""
        self._snapshot_pending = False
        self._snapshot_protected = False
        self._ghost_text = ""
        self._ghost_position = 0
        self.process = WorkerProcess(self)
        self.device_process = WorkerProcess(self)
        self.mic_device_process = WorkerProcess(self)
        self._device_source = "system"
        self.device_process.finished.connect(self.on_device_list_finished)
        self.mic_device_process.finished.connect(self.on_mic_device_list_finished)
        self.process.readyReadStandardOutput.connect(self.read_stdout)
        self.process.readyReadStandardError.connect(self.read_stderr)
        self.process.started.connect(self.on_started)
        self.process.finished.connect(self.on_finished)
        self.process.errorOccurred.connect(self.on_process_error)
        self.build_ui()
        self.tray_icon = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = QSystemTrayIcon(self.windowIcon(), self)
            self.tray_icon.setToolTip("LLM")
            tray_menu = QMenu(self)
            tray_menu.addAction("Show or hide LLM", self.toggle_window_visibility)
            tray_menu.addAction("Quit LLM", self.close)
            self.tray_icon.setContextMenu(tray_menu)
            self.tray_icon.activated.connect(self.on_tray_activated)
            self.tray_icon.show()
        self._hotkey_filter = None
        self._registered_hotkey_ids: list[int] = []
        if sys.platform == "win32":
            callbacks = {
                HOTKEY_ID: self.toggle_window_visibility,
                PRIVACY_HOTKEY_ID: self.hide_sensitive_content,
            }
            hotkeys = ((HOTKEY_ID, 0x0002, ord("G")), (PRIVACY_HOTKEY_ID, 0x0006, ord("H")))
            self._hotkey_filter = GlobalHotkeyFilter(callbacks)
            for hotkey_id, modifiers, key in hotkeys:
                if ctypes.windll.user32.RegisterHotKey(None, hotkey_id, modifiers, key):
                    self._registered_hotkey_ids.append(hotkey_id)
            if HOTKEY_ID not in self._registered_hotkey_ids:
                # Use a second shortcut when Ctrl+G is already registered.
                if ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, 0x0003, ord("G")):
                    self._registered_hotkey_ids.append(HOTKEY_ID)
                    self.status.setText("Ctrl+Alt+G toggles NOVA (Ctrl+G is unavailable)")
            if self._registered_hotkey_ids:
                QApplication.instance().installNativeEventFilter(self._hotkey_filter)
            if HOTKEY_ID not in self._registered_hotkey_ids:
                self.status.setText("Global toggle unavailable; use the window controls")
            elif PRIVACY_HOTKEY_ID not in self._registered_hotkey_ids:
                self.status.setText("Ctrl+Shift+H is unavailable; its global shortcut is already in use")
        if self.privacy_settings["exclude_from_capture"]:
            QTimer.singleShot(0, lambda: self.apply_capture_exclusion(True))
        QTimer.singleShot(0, self.refresh_audio_devices)
        if self.transcript_file.is_file():
            try:
                saved_transcript = read_text(self.transcript_file).strip()
            except (OSError, RuntimeError, ValueError):
                saved_transcript = ""
            if saved_transcript:
                self.transcript_view.setPlainText(saved_transcript)
                self.status.setText("Saved transcript ready")

    def build_ui(self) -> None:
        self.setObjectName("novaRoot")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = DragBar(self)
        header.setObjectName("header")
        header.setFixedHeight(62)
        header_row = QHBoxLayout(header)
        header_row.setContentsMargins(24, 0, 20, 0)
        header_row.setSpacing(15)
        brand = QLabel("LLM")
        brand.setObjectName("brand")
        separator = QFrame()
        separator.setObjectName("headerSeparator")
        separator.setFixedSize(1, 30)
        app_name = QLabel("Desktop Copilot")
        app_name.setObjectName("appName")
        header_row.addWidget(brand)
        header_row.addWidget(separator)
        header_row.addWidget(app_name)
        header_row.addStretch(1)

        status_pill = QFrame()
        status_pill.setObjectName("statusPill")
        status_layout = QHBoxLayout(status_pill)
        status_layout.setContentsMargins(12, 5, 12, 5)
        status_layout.setSpacing(8)
        status_dot = QLabel("●")
        status_dot.setObjectName("statusDot")
        self.status = QLabel("Transcript ready")
        self.status.setObjectName("status")
        status_layout.addWidget(status_dot)
        status_layout.addWidget(self.status)
        header_row.addWidget(status_pill)
        self.recording_indicator = QLabel("● REC")
        self.recording_indicator.setObjectName("recordingIndicator")
        self.recording_indicator.hide()
        header_row.addWidget(self.recording_indicator)
        compact_button = QPushButton("Compact view")
        compact_button.setToolTip("Open the small copilot window")
        compact_button.clicked.connect(self.open_mini_copilot)
        header_row.addWidget(compact_button)
        self.transparency_button = QPushButton("Transparency: Off")
        self.transparency_button.setObjectName("transparencyButton")
        self.transparency_button.setCheckable(True)
        self.transparency_button.setToolTip("Toggle window transparency")
        self.transparency_button.toggled.connect(self.toggle_transparency)
        header_row.addWidget(self.transparency_button)
        self.settings_button = QPushButton("Privacy settings")
        self.settings_button.setObjectName("headerButton")
        self.settings_button.setToolTip("Privacy and security settings")
        self.settings_button.clicked.connect(self.open_privacy_settings)
        header_row.addWidget(self.settings_button)
        minimize = QPushButton("−")
        minimize.setObjectName("windowButton")
        minimize.clicked.connect(self.showMinimized)
        header_row.addWidget(minimize)
        close = QPushButton("×")
        close.setObjectName("windowButton")
        close.clicked.connect(self.close)
        header_row.addWidget(close)
        root.addWidget(header)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(24, 18, 24, 18)
        page_layout.setSpacing(12)
        content_scroll = QScrollArea()
        content_scroll.setObjectName("contentScroll")
        content_scroll.setWidgetResizable(True)
        content_scroll.setFrameShape(QFrame.Shape.NoFrame)
        content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sections = QWidget()
        sections.setObjectName("page")
        sections.setMinimumWidth(0)
        sections.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        content = QVBoxLayout(sections)
        content.setContentsMargins(0, 0, 8, 0)
        content.setSpacing(12)

        hero = QFrame()
        hero.setObjectName("hero")
        hero.setMinimumHeight(194)
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(24, 18, 24, 16)
        hero_layout.setSpacing(12)
        hero_main = QHBoxLayout()
        hero_copy = QVBoxLayout()
        hero_copy.setSpacing(2)
        hero_title_row = QHBoxLayout()
        hero_nova = QLabel("LLM")
        hero_nova.setObjectName("heroNOVA")
        hero_nova.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        hero_copilot = QLabel("Copilot")
        hero_copilot.setObjectName("heroCopilot")
        hero_copilot.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        hero_title_row.addWidget(hero_nova)
        hero_title_row.addWidget(hero_copilot)
        hero_title_row.addStretch(1)
        hero_copy.addLayout(hero_title_row)
        hero_subtitle = QLabel("Press Space in LLM to start, pause or resume listening.")
        hero_subtitle.setObjectName("heroSubtitle")
        hero_subtitle.setWordWrap(True)
        hero_subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hero_copy.addWidget(hero_subtitle)
        hero_main.addLayout(hero_copy, 2)
        hero_main.addWidget(WaveAccent(hero), 1)
        self.start_button = QPushButton("▶   Start Listening")
        self.start_button.setObjectName("primaryButton")
        self.start_button.setProperty("novaListeningControl", True)
        self.start_button.setToolTip("Start listening (Space when NOVA is focused)")
        self.start_button.setMinimumSize(175, 54)
        self.stop_button = QPushButton("■   Stop")
        self.stop_button.setObjectName("stopButton")
        self.stop_button.setMinimumSize(90, 54)
        self.stop_button.setEnabled(False)
        self.pause_button = QPushButton("Ⅱ   Pause")
        self.pause_button.setObjectName("stopButton")
        self.pause_button.setProperty("novaListeningControl", True)
        self.pause_button.setToolTip("Pause or resume listening (Space when NOVA is focused)")
        self.pause_button.setMinimumSize(90, 54)
        self.pause_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_session)
        self.stop_button.clicked.connect(self.stop_session)
        self.pause_button.clicked.connect(self.toggle_pause)
        hero_layout.addLayout(hero_main)

        hero_actions = QHBoxLayout()
        hero_actions.addStretch(1)
        hero_actions.addWidget(self.start_button)
        hero_actions.addWidget(self.pause_button)
        hero_actions.addWidget(self.stop_button)
        hero_layout.addLayout(hero_actions)

        content.addWidget(hero)

        settings_panel = QFrame()
        settings_panel.setObjectName("settingsPanel")
        settings_layout = QVBoxLayout(settings_panel)
        settings_layout.setContentsMargins(14, 10, 14, 12)
        settings_layout.setSpacing(8)
        settings_heading = QLabel("☷   Audio & Model Settings")
        settings_heading.setObjectName("settingsHeading")
        settings_heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        settings_layout.addWidget(settings_heading)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)

        def setting_cell(icon: str, label_text: str, control: QWidget) -> QFrame:
            cell = QFrame()
            cell.setObjectName("settingCell")
            cell.setMinimumWidth(0)
            cell.setMinimumHeight(48)
            row = QHBoxLayout(cell)
            row.setContentsMargins(11, 5, 9, 5)
            row.setSpacing(8)
            icon_label = QLabel(icon)
            icon_label.setObjectName("settingIcon")
            icon_label.setFixedWidth(20)
            text_label = QLabel(label_text)
            text_label.setObjectName("settingLabel")
            text_label.setFixedWidth(88)
            row.addWidget(icon_label)
            row.addWidget(text_label)
            control.setMinimumWidth(0)
            control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            row.addWidget(control, 1)
            return cell

        self.source = QComboBox()
        self.source.addItem("System audio", "system")
        self.source.addItem("Microphone", "mic")
        self.source.addItem("System audio + Microphone", "both")
        self.device = QComboBox()
        self.device.addItem("Default device", None)
        self.device.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.device.setMinimumContentsLength(12)
        self.device.setMinimumWidth(0)
        self.mic_device = QComboBox()
        self.mic_device.addItem("Default microphone", None)
        self.mic_device.setMinimumWidth(0)
        self.source.currentIndexChanged.connect(lambda _index: self.refresh_audio_devices())
        self.language = QComboBox()
        self.language.addItem("English", "en")
        self.language.addItem("Hindi", "hi")
        self.language.addItem("Spanish", "es")
        self.language.addItem("French", "fr")
        self.language.addItem("German", "de")
        self.language.addItem("Japanese", "ja")
        self.language.addItem("Portuguese", "pt")
        self.language.addItem("Italian", "it")
        self.language.addItem("Auto", "auto")
        self.whisper_model = QComboBox()
        self.whisper_model.addItem("Whisper Tiny - faster", "tiny")
        self.whisper_model.addItem("Whisper Base - more accurate", "base")
        self.whisper_model.addItem("Whisper Small - recommended", "small")
        self.whisper_model.addItem("Groq Whisper Large V3 Turbo", "groq")
        from nova_groq_stt import groq_stt_key
        self.whisper_model.setCurrentIndex(self.whisper_model.findData("groq" if groq_stt_key() else "small"))
        self.window_size = QComboBox()
        self.window_size.addItem("3 sec - faster", 3)
        self.window_size.addItem("5 sec - more context", 5)
        def update_window_setting():
            self.window_size.setEnabled(self.whisper_model.currentData() != "groq")
        self.whisper_model.currentIndexChanged.connect(lambda _index: update_window_setting())
        update_window_setting()
        self.ai_provider = QComboBox()
        self.ai_provider.addItem("Auto (configured)", "auto")
        self.ai_provider.addItem("Local Ollama only", "local")
        self.ai_provider.addItem("Groq cloud (fast)", "groq")
        self.ai_provider.addItem("OpenRouter cloud", "openrouter")
        provider_index = self.ai_provider.findData(os.environ.get("NOVA_AI_PROVIDER", "auto"))
        if provider_index >= 0:
            self.ai_provider.setCurrentIndex(provider_index)
        self.ai_provider.currentIndexChanged.connect(
            lambda _index: os.environ.__setitem__("NOVA_AI_PROVIDER", str(self.ai_provider.currentData()))
        )
        if self.privacy_settings["privacy_mode"]:
            self.ai_provider.setCurrentIndex(self.ai_provider.findData("local"))
            self.ai_provider.setEnabled(False)
        self.auto_answer = QCheckBox("Automatic answers")
        self.auto_answer.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.auto_answer.setChecked(True)
        grid.addWidget(setting_cell("♩", "Audio Input", self.source), 0, 0)
        grid.addWidget(setting_cell("▣", "Device Index", self.device), 0, 1)
        grid.addWidget(setting_cell("◎", "Language", self.language), 0, 2)
        grid.addWidget(setting_cell("▱", "Model", self.whisper_model), 1, 0)
        grid.addWidget(setting_cell("◴", "Local window size", self.window_size), 1, 1)
        answer_cell = QFrame()
        answer_cell.setObjectName("settingCell")
        answer_layout = QHBoxLayout(answer_cell)
        answer_layout.setContentsMargins(10, 5, 8, 5)
        answer_layout.addWidget(self.auto_answer)
        grid.addWidget(answer_cell, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        grid.addWidget(setting_cell("AI", "AI Provider", self.ai_provider), 2, 0, 1, 3)
        self.mic_device_cell = setting_cell("♩", "Microphone", self.mic_device)
        grid.addWidget(self.mic_device_cell, 3, 0, 1, 3)
        self.mic_device_cell.hide()
        settings_layout.addLayout(grid)
        content.addWidget(settings_panel)

        transcript_panel = QFrame()
        transcript_panel.setObjectName("panel")
        transcript_layout = QVBoxLayout(transcript_panel)
        transcript_layout.setContentsMargins(14, 12, 14, 12)
        transcript_layout.setSpacing(8)
        transcript_header = QHBoxLayout()
        transcript_title = QLabel("☷   Live Transcript")
        transcript_title.setObjectName("panelTitle")
        live_badge = QLabel("● Live")
        live_badge.setObjectName("liveBadge")
        self.copy_transcript_button = QPushButton("Copy")
        self.copy_transcript_button.setObjectName("panelAction")
        self.copy_transcript_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.transcript_view.toPlainText())
        )
        transcript_header.addWidget(transcript_title)
        transcript_header.addStretch(1)
        transcript_header.addWidget(live_badge)
        transcript_header.addWidget(self.copy_transcript_button)
        transcript_layout.addLayout(transcript_header)
        transcript_rule = QFrame()
        transcript_rule.setObjectName("panelRule")
        transcript_rule.setFixedHeight(1)
        transcript_layout.addWidget(transcript_rule)
        self.transcript_view = QPlainTextEdit()
        self.transcript_view.setReadOnly(True)
        self.transcript_view.setPlaceholderText("Your live transcript will appear here...")
        self.transcript_view.setObjectName("transcriptView")
        transcript_layout.addWidget(self.transcript_view, 1)

        response_panel = QFrame()
        response_panel.setObjectName("panel")
        response_layout = QVBoxLayout(response_panel)
        response_layout.setContentsMargins(14, 12, 14, 12)
        response_layout.setSpacing(8)
        response_header = QHBoxLayout()
        response_title = QLabel("LLM Responses")
        response_title.setObjectName("panelTitle")
        self.copy_response_button = QPushButton("Copy")
        self.copy_response_button.setObjectName("panelAction")
        self.copy_response_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.response_view.toPlainText())
        )
        self.clear_response_button = QPushButton("Clear")
        self.clear_response_button.setObjectName("panelAction")
        self.clear_response_button.clicked.connect(lambda: self.response_view.clear())
        response_header.addWidget(response_title)
        response_header.addStretch(1)
        response_header.addWidget(self.copy_response_button)
        response_header.addWidget(self.clear_response_button)
        response_layout.addLayout(response_header)
        response_rule = QFrame()
        response_rule.setObjectName("panelRule")
        response_rule.setFixedHeight(1)
        response_layout.addWidget(response_rule)
        self.response_view = QPlainTextEdit()
        self.response_view.setReadOnly(True)
        self.response_view.setPlaceholderText("LLM answers appear here...")
        self.response_view.setObjectName("responseView")
        response_layout.addWidget(self.response_view, 1)
        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setObjectName("workspaceTabs")
        self.workspace_tabs.addTab(content_scroll, "Controls")
        self.workspace_tabs.addTab(transcript_panel, "Live Transcript")
        self.workspace_tabs.addTab(response_panel, "Answers")
        snapshot_panel = QFrame()
        snapshot_panel.setObjectName("panel")
        snapshot_layout = QVBoxLayout(snapshot_panel)
        snapshot_header = QHBoxLayout()
        snapshot_header.addWidget(QLabel("Screen snapshot"))
        self.snapshot_monitor = QComboBox()
        try:
            import mss
            with mss.MSS() as capture:
                for index, screen in enumerate(capture.monitors[1:], 1):
                    self.snapshot_monitor.addItem(
                        f"Screen {index} · {screen['width']}×{screen['height']}", index)
        except Exception:
            pass
        snapshot_header.addWidget(self.snapshot_monitor, 1)
        self.snapshot_button = QPushButton("Take snapshot")
        self.snapshot_button.clicked.connect(self.take_snapshot)
        snapshot_header.addWidget(self.snapshot_button)
        self.snapshot_save = QPushButton("Save as…")
        self.snapshot_save.setEnabled(False)
        self.snapshot_save.clicked.connect(self.save_snapshot)
        snapshot_header.addWidget(self.snapshot_save)
        snapshot_layout.addLayout(snapshot_header)
        self.snapshot_notice = QLabel("Snapshots stay in memory until you choose Save. Windows capture exclusion is required for preview.")
        self.snapshot_notice.setWordWrap(True)
        snapshot_layout.addWidget(self.snapshot_notice)
        self.snapshot_preview = SnapshotPreview()
        snapshot_layout.addWidget(self.snapshot_preview, 1)
        self.workspace_tabs.addTab(snapshot_panel, "Snapshot")
        self.workspace_tabs.currentChanged.connect(self.clear_workspace_notification)

        ask_bar = QFrame()
        ask_bar.setObjectName("askBar")
        ask_layout = QHBoxLayout(ask_bar)
        ask_layout.setContentsMargins(15, 8, 9, 8)
        ask_layout.setSpacing(9)
        ask_star = QLabel("✦")
        ask_star.setObjectName("askIcon")
        self.question = QLineEdit()
        self.question.setObjectName("questionInput")
        self.question.setPlaceholderText("Ask LLM about the conversation...")
        self.question.returnPressed.connect(self.send_question)
        self.ask_button = QPushButton("➤  Ask")
        self.ask_button.setObjectName("askButton")
        self.ask_button.clicked.connect(self.send_question)
        ask_layout.addWidget(ask_star)
        ask_layout.addWidget(self.question, 1)
        ask_layout.addWidget(self.ask_button)
        content_scroll.setWidget(sections)
        page_layout.addWidget(self.workspace_tabs, 1)
        page_layout.addWidget(ask_bar)
        body.addWidget(page, 1)
        root.addLayout(body, 1)

        self.setStyleSheet(
            """
            QWidget#novaRoot { background: #031713; color: #eef9f4; font: 10pt 'Segoe UI'; }
            QWidget#page { background: #031713; }
            QScrollArea#contentScroll { background: #031713; border: 0; }
            QTabWidget#workspaceTabs::pane { border: 1px solid #164638; border-radius: 10px; background: #041b17; }
            QTabWidget#workspaceTabs QTabBar::tab { background: #06251d; color: #b5d3c4; padding: 10px 18px; margin-right: 4px; border-radius: 7px; font-weight: 600; }
            QTabWidget#workspaceTabs QTabBar::tab:selected { background: #175c42; color: #effff5; }
            QScrollBar:vertical { background: #041b17; width: 9px; margin: 2px; border-radius: 4px; }
            QScrollBar::handle:vertical { background: #236c50; min-height: 30px; border-radius: 4px; }
            QScrollBar::handle:vertical:hover { background: #39a875; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
            QFrame#header { background: #041b17; border-bottom: 1px solid #164638; }
            QLabel#brand { color: #67f0ac; font-size: 19pt; font-weight: 800; }
            QLabel#appName { color: #eff8f3; font-size: 13pt; font-weight: 600; }
            QFrame#headerSeparator { background: #24745a; }
            QFrame#statusPill { background: #06251d; border: 1px solid #22654d; border-radius: 15px; }
            QLabel#statusDot { color: #57f0a5; font-size: 10pt; }
            QLabel#recordingIndicator { color: #ffad73; background: #392014; border: 1px solid #87502b; border-radius: 9px; padding: 5px 9px; font-size: 9pt; font-weight: 700; }
            QLabel#status { color: #d6ede2; font-size: 9pt; }
            QFrame#sidebar { background: #041b17; border-right: 1px solid #164638; }
            QPushButton#navButton {
                background: transparent; color: #d9e9e1; border: 0; border-radius: 10px;
                text-align: left; padding: 11px 13px; font-size: 10.5pt;
            }
            QPushButton#navButton:hover { background: #10382b; }
            QPushButton#navButton[selected="true"] { background: #155d40; color: #f2fff7; font-weight: 700; }
            QPushButton#navButton:disabled { color: #759087; }
            QFrame#sidebarRule { background: #164638; margin: 9px 5px; }
            QMenu { background: #09271f; color: #eaf7f0; border: 1px solid #287258; padding: 5px; }
            QMenu::item { padding: 8px 22px; border-radius: 5px; }
            QMenu::item:selected { background: #14583d; }
            QFrame#hero {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #07392b, stop:0.62 #05271f, stop:1 #041f1a);
                border: 1px solid #28765a; border-radius: 18px;
            }
            QLabel#heroNOVA { color: #57eaa0; font-size: 28pt; font-weight: 800; }
            QLabel#heroCopilot { color: #f3faf6; font-size: 27pt; font-weight: 750; }
            QLabel#heroSubtitle { color: #d0e7dc; font-size: 11pt; }
            QLabel#heroFeature { color: #e3f4ec; background: #082d23; border: 1px solid #246d52; border-radius: 10px; padding: 8px 12px; font-size: 9pt; }
            QLabel#sectionTitle { color: #f0f8f4; font-size: 12pt; font-weight: 700; padding-left: 2px; }
            QPushButton#quickCard { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0d3328, stop:1 #08271f); border: 1px solid #23674f; border-radius: 13px; }
            QPushButton#quickCard:hover { border: 1px solid #69dba0; }
            QLabel#cardIcon { color: #70efb0; font-size: 21pt; }
            QLabel#cardTitle { color: #f1faf5; font-size: 10.5pt; font-weight: 700; }
            QLabel#cardSubtitle { color: #a9cbbb; font-size: 9pt; }
            QFrame#settingsPanel { background: #06251d; border: 1px solid #216249; border-radius: 13px; }
            QLabel#settingsHeading { color: #eff9f3; font-size: 11pt; font-weight: 700; padding-bottom: 2px; }
            QFrame#settingCell { background: #0a2c22; border: 1px solid #164d39; border-radius: 10px; }
            QLabel#settingIcon { color: #65e9a3; font-size: 12pt; }
            QLabel#settingLabel { color: #d1e5da; font-size: 9pt; }
            QComboBox, QLineEdit { background: #041f19; color: #eef8f3; border: 1px solid #23644c; border-radius: 8px; padding: 8px 10px; min-height: 20px; }
            QComboBox QAbstractItemView { background: #09271f; color: #eef8f3; selection-background-color: #176142; }
            QCheckBox { color: #e4f4eb; spacing: 7px; font-size: 9pt; }
            QCheckBox::indicator { width: 17px; height: 17px; }
            QCheckBox::indicator:checked { background: #4be895; border: 1px solid #4be895; border-radius: 4px; }
            QCheckBox::indicator:unchecked { background: #041f19; border: 1px solid #4c7f69; border-radius: 4px; }
            QPushButton#toolButton { background: #082c22; color: #eff8f3; border: 1px solid #1e6249; border-radius: 12px; padding: 9px 5px; font-size: 9.5pt; font-weight: 600; }
            QPushButton#toolButton:hover { background: #104330; border-color: #50d890; }
            QPushButton#toolButton:disabled { background: #08251e; color: #678273; border-color: #163e2f; }
            QFrame#panel { background: #041f19; border: 1px solid #236c50; border-radius: 14px; }
            QLabel#panelTitle { color: #f0faf5; font-size: 12pt; font-weight: 700; }
            QLabel#liveBadge { color: #62f1a8; background: #083b29; border: 1px solid #198052; border-radius: 11px; padding: 4px 10px; font-size: 9pt; }
            QFrame#panelRule { background: #1b5740; }
            QPlainTextEdit { background: transparent; color: #e4f3eb; border: 0; padding: 5px; font: 10pt 'Segoe UI'; }
            QFrame#askBar { background: #08261e; border: 1px solid #2a825c; border-radius: 13px; }
            QLabel#askIcon { color: #61edaa; font-size: 17pt; }
            QLineEdit#questionInput { background: transparent; border: 0; padding: 8px; font-size: 10pt; }
            QPushButton#primaryButton, QPushButton#askButton { background: #4be895; color: #04251a; border: 0; border-radius: 12px; padding: 12px 17px; font-weight: 750; }
            QPushButton#primaryButton:hover, QPushButton#askButton:hover { background: #72f3ad; }
            QPushButton#stopButton { background: #102d25; color: #a8c1b4; border: 1px solid #36584a; border-radius: 12px; padding: 10px 14px; }
            QPushButton#stopButton:disabled { color: #82998e; background: #0b241d; border-color: #274637; }
            QPushButton#transparencyButton { background: #0a2c22; color: #d9eee3; border: 1px solid #286c50; border-radius: 8px; padding: 7px 9px; font-weight: 600; }
            QPushButton#transparencyButton:checked { background: #4be895; color: #04251a; border-color: #4be895; }
            QPushButton#transparencyButton:hover { border-color: #62f1a8; }
            QPushButton#panelAction { background: transparent; color: #a6c9b6; border: 1px solid #235640; border-radius: 8px; padding: 5px 9px; font-size: 9pt; }
            QPushButton#panelAction:hover { background: #104330; color: #e8f8ef; }
            QPushButton#headerButton, QPushButton#windowButton { background: transparent; color: #e6f4ec; border: 0; border-left: 1px solid #174536; border-radius: 0; padding: 8px 13px; font-size: 13pt; }
            QPushButton#headerButton:hover, QPushButton#windowButton:hover { background: #0b3025; }
            """
        )

    def open_privacy_settings(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop the active task before changing privacy settings")
            return
        dialog = PrivacySettingsDialog(self.privacy_settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.values()
        if updated["privacy_mode"]:
            try:
                encrypt_bytes(b"NOVA privacy check")
                from nova_profiles import protect_existing_profiles
                protect_existing_profiles()
                from nova_notes import protect_existing_notes
                protect_existing_notes()
                if TRANSCRIPT_FILE.is_file():
                    transcript = read_text(TRANSCRIPT_FILE)
                    if updated["redact_transcript"]:
                        transcript = redact_transcript(transcript)
                    write_protected_text(ENCRYPTED_TRANSCRIPT_FILE, transcript)
                    TRANSCRIPT_FILE.unlink()
                elif ENCRYPTED_TRANSCRIPT_FILE.is_file() and updated["redact_transcript"]:
                    transcript = redact_transcript(read_text(ENCRYPTED_TRANSCRIPT_FILE))
                    write_protected_text(ENCRYPTED_TRANSCRIPT_FILE, transcript)
            except Exception as exc:
                QMessageBox.warning(self, "Privacy Mode unavailable", f"Could not enable encrypted local storage: {exc}")
                return
        try:
            save_privacy_settings(updated)
        except OSError as exc:
            QMessageBox.warning(self, "Privacy settings not saved", str(exc))
            return
        self.privacy_settings = updated
        self.transcript_file = (ENCRYPTED_TRANSCRIPT_FILE if ENCRYPTED_TRANSCRIPT_FILE.is_file()
                                else TRANSCRIPT_FILE)
        if updated["privacy_mode"]:
            self.ai_provider.setCurrentIndex(self.ai_provider.findData("local"))
            self.ai_provider.setEnabled(False)
            self.transcript_view.clear()
            self.response_view.clear()
            self.status.setText("Privacy Mode enabled · Local AI · encrypted transcript")
        else:
            self.ai_provider.setEnabled(True)
            self.status.setText("Privacy Mode disabled")
        self.apply_capture_exclusion(bool(updated["exclude_from_capture"]))
        cleanup_old_artifacts(retention_days=updated["retention_days"])

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if hasattr(self, "privacy_settings"):
            # Apply after Qt has created and shown the native top-level window.
            QTimer.singleShot(0, lambda: self.apply_capture_exclusion(
                bool(self.privacy_settings["exclude_from_capture"])
            ) if self.isVisible() else None)

    def apply_capture_exclusion(self, enabled: bool) -> bool:
        enabled = enabled or getattr(self, "_snapshot_protected", False)
        success, detail = set_window_capture_excluded(int(self.winId()), enabled)
        self.capture_exclusion_active = bool(enabled and success)
        if self.mini_dialog is not None:
            self.mini_dialog.refresh_capture_exclusion()
        if enabled and not success:
            self.status.setText(f"Capture protection unavailable: {detail}")
        return success

    def hide_sensitive_content(self) -> None:
        if not getattr(self, "_privacy_shield_active", False):
            self._privacy_shield_active = True
            self._snapshot_pending = False
            if self.process_mode == "session" and self.process.state() == QProcess.ProcessState.Running and not self.is_paused:
                self.toggle_pause()
            elif self.process_mode == "dictation" and self.process.state() == QProcess.ProcessState.Running:
                self.process.terminate()
                QTimer.singleShot(1000, self.kill_if_needed)
            self.transcript_view.clear()
            self.response_view.clear()
            self.question.clear()
            self.snapshot_preview.set_snapshot(QPixmap())
            self.snapshot_save.setEnabled(False)
            self._snapshot_protected = False
            self.apply_capture_exclusion(True)
            self.hide()
            return
        self._privacy_shield_active = False
        self.show()
        self.apply_capture_exclusion(bool(self.privacy_settings["exclude_from_capture"]))
        self.raise_()
        self.activateWindow()
        self.status.setText("Sensitive content hidden · display cleared")

    def _process_environment(self) -> QProcessEnvironment:
        environment = QProcessEnvironment.systemEnvironment()
        privacy = bool(self.privacy_settings["privacy_mode"])
        environment.insert("PYTHONUTF8", "1")
        environment.insert("NOVA_PRIVACY_MODE", "1" if privacy else "0")
        environment.insert("NOVA_REDACT_TRANSCRIPT", "1" if privacy and self.privacy_settings["redact_transcript"] else "0")
        provider = "local" if privacy else str(self.ai_provider.currentData())
        environment.insert("NOVA_AI_PROVIDER", provider)
        return environment
    def clear_workspace_notification(self, index):
        titles = ("Controls", "Live Transcript", "Answers", "Snapshot")
        if 0 <= index < len(titles):
            self.workspace_tabs.setTabText(index, titles[index])
        if hasattr(self, "snapshot_preview"):
            self._snapshot_protected = index == 3 and not self.snapshot_preview.original.isNull()
            if not self.apply_capture_exclusion(bool(self.privacy_settings["exclude_from_capture"])) and self._snapshot_protected:
                self._snapshot_protected = False
                self.snapshot_preview.set_snapshot(QPixmap())
                self.snapshot_save.setEnabled(False)
                self.snapshot_notice.setText("Preview unavailable because capture exclusion failed.")

    def notify_workspace_tab(self, index):
        if self.workspace_tabs.currentIndex() != index:
            titles = ("Controls", "Live Transcript", "Answers")
            self.workspace_tabs.setTabText(index, titles[index] + " ●")

    def take_snapshot(self):
        if self._snapshot_pending:
            return
        supported, detail = capture_exclusion_supported()
        if not supported:
            self.snapshot_notice.setText(detail)
            return
        monitor = self.snapshot_monitor.currentData()
        if monitor is None:
            self.snapshot_notice.setText("No screen is available.")
            return
        self._snapshot_pending = True
        self.hide()
        QTimer.singleShot(350, lambda: self.capture_snapshot(monitor) if self._snapshot_pending else None)

    def capture_snapshot(self, monitor):
        try:
            import mss
            from mss import tools
            with mss.MSS() as capture:
                if monitor >= len(capture.monitors):
                    raise ValueError("The selected screen is unavailable.")
                shot = capture.grab(capture.monitors[monitor])
                png = tools.to_png(shot.rgb, shot.size)
            image = QPixmap()
            if not image.loadFromData(png, "PNG"):
                raise ValueError("Could not decode the snapshot.")
            self._snapshot_protected = True
            self.show()
            if not self.apply_capture_exclusion(True):
                self._snapshot_protected = False
                self.snapshot_preview.set_snapshot(QPixmap())
                self.snapshot_preview.setText("Preview unavailable because capture exclusion failed.")
                self.snapshot_save.setEnabled(False)
                self.snapshot_notice.setText("Windows could not protect the preview.")
                self.apply_capture_exclusion(bool(self.privacy_settings["exclude_from_capture"]))
                return
            self.snapshot_preview.set_snapshot(image)
            self.snapshot_save.setEnabled(True)
            self.snapshot_notice.setText("Preview protected by Windows capture exclusion where supported. Snapshot is in memory.")
        except Exception as exc:
            self.snapshot_notice.setText(f"Snapshot failed: {exc}")
        finally:
            self._snapshot_pending = False
            self.show()
            self.raise_()
            self.activateWindow()

    def save_snapshot(self):
        image = self.snapshot_preview.original
        if image.isNull():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save snapshot", "snapshot.png", "PNG image (*.png)")
        if path and not image.save(path, "PNG"):
            self.snapshot_notice.setText("Could not save the snapshot.")

    def insert_response_stream(self, text):
        bar = self.response_view.verticalScrollBar()
        position = bar.value()
        following = position >= bar.maximum() - 2
        cursor = self.response_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text)
        bar.setValue(bar.maximum() if following else position)

    def refresh_audio_devices(self) -> None:
        if self.source is None:
            return
        both = self.source.currentData() == "both"
        self.mic_device_cell.setVisible(both)
        if both and self.mic_device_process.state() == QProcess.ProcessState.NotRunning:
            self.mic_device_process.setWorkingDirectory(str(ROOT))
            self.mic_device_process.setProgram(sys.executable)
            self.mic_device_process.setArguments(["-u", str(ROOT / "nova_audio.py"), "--list-devices"])
            self.mic_device_process.setProcessEnvironment(self._process_environment())
            self.mic_device_process.start()
        if self.device_process.state() != QProcess.ProcessState.NotRunning:
            self.device_process.kill()
            return
        self._device_source = str(self.source.currentData())
        script = "nova_system_audio.py" if self._device_source in ("system", "both") else "nova_audio.py"
        self.device_process.setWorkingDirectory(str(ROOT))
        self.device_process.setProgram(sys.executable)
        self.device_process.setArguments(["-u", str(ROOT / script), "--list-devices"])
        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.device_process.setProcessEnvironment(environment)
        self.device_process.start()

    def on_device_list_finished(self, exit_code: int, _exit_status) -> None:
        source = self._device_source
        if source != self.source.currentData():
            self.refresh_audio_devices()
            return
        output = bytes(self.device_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        selected = self.device.currentData()
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem("Default device", None)
        for line in output.splitlines():
            match = re.match(r"\s*(\d+)\s*:\s*(.+?)\s*$", line)
            if match:
                self.device.addItem(f"{match.group(1)}: {match.group(2)}", int(match.group(1)))
        index = self.device.findData(selected)
        self.device.setCurrentIndex(index if index >= 0 else 0)
        self.device.blockSignals(False)
        if exit_code != 0 and not self.device.count() > 1:
            self.status.setText("Could not list audio devices; default remains available")

    def on_mic_device_list_finished(self, exit_code, _status):
        output = bytes(self.mic_device_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        selected = self.mic_device.currentData()
        self.mic_device.clear()
        self.mic_device.addItem("Default microphone", None)
        for line in output.splitlines():
            match = re.match(r"\s*(\d+)\s*:\s*(.+?)\s*$", line)
            if match:
                self.mic_device.addItem(f"{match.group(1)}: {match.group(2)}", int(match.group(1)))
        index = self.mic_device.findData(selected)
        self.mic_device.setCurrentIndex(max(0, index))

    def toggle_transparency(self, enabled: bool) -> None:
        self.setWindowOpacity(0.84 if enabled else 1.0)
        self.transparency_button.setText("Transparency: On" if enabled else "Transparency: Off")
        self.status.setText("Window transparency on" if enabled else "Window transparency off")

    def toggle_window_visibility(self) -> None:
        if self.isVisible():
            # Keep audio capture from continuing while the assistant is hidden.
            if self.process_mode == "session" and self.process.state() == QProcess.ProcessState.Running:
                if not self.is_paused:
                    self.toggle_pause()
            elif self.process_mode == "dictation" and self.process.state() == QProcess.ProcessState.Running:
                self.process.terminate()
                QTimer.singleShot(1000, self.kill_if_needed)
            self.hide()
            return
        if self.isMinimized():
            self.showNormal()
        self._privacy_shield_active = False
        self.apply_capture_exclusion(bool(self.privacy_settings["exclude_from_capture"]))
        self.show()
        self.raise_()
        self.activateWindow()

    def on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_window_visibility()

    def start_session(self, reuse_setup: bool = False) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        if not getattr(sys, "frozen", False) and not SESSION_SCRIPT.is_file():
            self.status.setText("Session script missing")
            return

        from nova_profile_dialog import SessionSetupDialog

        if not reuse_setup or self._last_session_setup is None:
            setup = SessionSetupDialog("automatic" if self.auto_answer.isChecked() else "manual", self)
            if setup.exec() != setup.DialogCode.Accepted:
                return
            self._last_session_setup = (setup.selected_profile_id(), setup._selected_profile,
                                        setup.response_mode_value(), setup.record_audio.isChecked())
        profile_id, profile, response_mode, record_audio = self._last_session_setup
        self.auto_answer.setChecked(response_mode == "automatic")
        if self.mini_dialog is not None:
            self.mini_dialog.refresh_mode()

        arguments = ["-u", str(SESSION_SCRIPT), "--source", self.source.currentData(), "--ui-protocol"]
        stt_model = self.whisper_model.currentData()
        arguments.extend(["--stt-provider", "groq" if stt_model == "groq" else "local"])
        arguments.extend(["--whisper-model", "small" if stt_model == "groq" else stt_model])
        arguments.extend(["--window-seconds", str(self.window_size.currentData())])
        device_index = self.device.currentData()
        if device_index is not None:
            arguments.extend(["--device", str(device_index)])
        if self.source.currentData() == "both" and self.mic_device.currentData() is not None:
            arguments.extend(["--mic-device", str(self.mic_device.currentData())])
        self.profile_id = profile_id
        language = (profile or {}).get("language", self.language.currentData())
        if language != "auto":
            arguments.extend(["--language", language])
        arguments.extend(["--response-mode", response_mode])
        if record_audio:
            from datetime import datetime
            audio_path = DATA_DIR / ("meeting-audio-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".nva")
            arguments.extend(["--record-audio", str(audio_path)])
        if profile_id is not None:
            arguments.extend(["--profile-id", str(profile_id)])
        if self.memory_session_id is not None:
            arguments.extend(["--memory-session-id", str(self.memory_session_id)])
        self.transcript_file = ENCRYPTED_TRANSCRIPT_FILE if self.privacy_settings["privacy_mode"] else TRANSCRIPT_FILE
        self.transcript_file.parent.mkdir(parents=True, exist_ok=True)
        arguments.extend(["--transcript-output", str(self.transcript_file)])
        if self.privacy_settings["privacy_mode"]:
            arguments.append("--encrypted-transcript")
            if self.privacy_settings["redact_transcript"]:
                arguments.append("--redact-transcript")

        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(ROOT))
        self.transcript_view.clear()
        self.response_view.clear()
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self._streaming_answer = False
        self._streamed_answer_chars = 0
        self.status.setText("Starting…")
        self.process.setProgram(sys.executable)
        self.process.setArguments(arguments)
        self.process_mode = "session"
        self.process.start()

    def stop_session(self) -> None:
        if self.process.state() == QProcess.ProcessState.NotRunning:
            return
        self.pause_button.setEnabled(False)
        self.process.write(b"/quit\n")
        self.status.setText("Stopping…")
        pid = self.process.processId()
        QTimer.singleShot(8000, lambda: self.force_stop_if_needed(pid))

    def toggle_pause(self) -> None:
        if self.process.state() != QProcess.ProcessState.Running or self.process_mode != "session":
            return
        self.is_paused = not self.is_paused
        if self.mini_dialog is not None:
            self.mini_dialog.set_listening(not self.is_paused)
        command = "/pause" if self.is_paused else "/resume"
        self.process.write((command + "\n").encode("utf-8"))
        self.pause_button.setText("▶   Resume" if self.is_paused else "Ⅱ   Pause")
        self.status.setText("Paused" if self.is_paused else "Listening")
        self.recording_indicator.setText("● PAUSED" if self.is_paused else self._recording_label())

    @staticmethod
    def is_listening_control(widget) -> bool:
        return bool(widget and widget.property("novaListeningControl"))

    def toggle_listening_shortcut(self) -> None:
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.start_session(reuse_setup=True)
        elif self.process_mode == "session" and self.process.state() == QProcess.ProcessState.Running:
            self.toggle_pause()

    def _recording_label(self) -> str:
        source = {"mic": "Microphone", "system": "System audio", "both": "System + Microphone"}.get(
            self.source.currentData(), "Audio")
        return f"● REC · {source}"

    def force_stop_if_needed(self, pid) -> None:
        if pid and self.process.processId() == pid and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.terminate()
            QTimer.singleShot(1500, lambda: self.kill_if_needed(pid))

    def kill_if_needed(self, pid) -> None:
        if pid and self.process.processId() == pid and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def send_question(self) -> None:
        text = self.question.text().strip()
        if not text:
            return
        state = self.process.state()
        if state == QProcess.ProcessState.NotRunning:
            if not self.transcript_view.toPlainText().strip() or not self.transcript_file.is_file():
                self.status.setText("Start listening to create transcript context")
                return
            self.workspace_tabs.setCurrentIndex(2)
            self.response_view.appendPlainText(f"You: {text}")
            self.question.clear()
            self._stderr_buffer = ""
            self._had_stderr = False
            arguments = [
                "-u",
                str(ROOT / "nova_llm.py"),
                "--context-file",
                str(self.transcript_file),
                "--prompt",
                text,
                "--ui-protocol",
            ]
            if self.profile_id is not None:
                arguments.extend(["--profile-id", str(self.profile_id)])
            self.process.setWorkingDirectory(str(ROOT))
            environment = self._process_environment()
            environment.insert("PYTHONUTF8", "1")
            self.process.setProcessEnvironment(environment)
            self.process.setProgram(sys.executable)
            self.process.setArguments(arguments)
            self.process_mode = "query"
            self.status.setText("Answering from saved transcript…")
            self.process.start()
            return
        if state != QProcess.ProcessState.Running:
            self.status.setText("NOVA is starting; try again in a moment")
            return
        if self.process_mode == "query":
            self.status.setText("NOVA is answering; wait for the response")
            return
        self.workspace_tabs.setCurrentIndex(2)
        self.process.write((text + "\n").encode("utf-8"))
        self.response_view.appendPlainText(f"You: {text}")
        self.question.clear()

    def start_practice(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop the current session before starting practice")
            return
        role = self.question.text().strip() or "general role"
        self.question.clear()
        self.response_view.appendPlainText(f"Practice interview: {role}")
        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProgram(sys.executable)
        practice_args = ["-u", str(ROOT / "nova_practice.py"), "--role", role, "--ui-protocol"]
        if self.profile_id is not None:
            practice_args.extend(["--profile-id", str(self.profile_id)])
        self.process.setArguments(practice_args)
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self._streaming_answer = False
        self._streamed_answer_chars = 0
        self.process_mode = "practice"
        self.status.setText("Starting mock interview practice…")
        self.process.start()

    def _start_productivity(self, tool: str, prompt: str, extra: list[str] | None = None) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop the current task before starting another tool")
            return
        self.response_view.appendPlainText(f"You ({tool}): {prompt}")
        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProgram(sys.executable)
        arguments = ["-u", str(ROOT / "nova_productivity.py"), tool,
                     "--prompt", prompt, "--ui-protocol", *(extra or [])]
        if self.profile_id is not None:
            arguments.extend(["--profile-id", str(self.profile_id)])
        self.process.setArguments(arguments)
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self._streaming_answer = False
        self._streamed_answer_chars = 0
        self.process_mode = "productivity"
        self.status.setText("NOVA is preparing your response…")
        self.process.start()

    def start_ai_feast(self) -> None:
        from nova_feast_dialog import FeastDialog
        dialog = FeastDialog(self.question.text().strip(), self)
        dialog.exec()

    def start_cv_review(self) -> None:
        mode, accepted = QInputDialog.getItem(
            self, "Magic CV", "Choose a workflow", ["Tailor resume and cover letter", "Review resume"], 0, False
        )
        if not accepted:
            return
        resume, _ = QFileDialog.getOpenFileName(
            self, "Choose resume", "", "Resume documents (*.pdf *.docx *.txt *.md *.rst)"
        )
        if not resume:
            return
        job, accepted = QInputDialog.getMultiLineText(
            self, "Magic CV", "Paste the job description:"
        )
        if not accepted or (mode.startswith("Tailor") and not job.strip()):
            return
        tool = "cv-build" if mode.startswith("Tailor") else "cv"
        self._start_productivity(tool, "Tailor my resume" if tool == "cv-build" else "Review my resume",
                                 ["--document", resume, "--job-description", job])

    def start_tests_practice(self) -> None:
        mode, accepted = QInputDialog.getItem(
            self, "Tests Practice", "Choose a source", ["Practice topic", "Visible practice question"], 0, False
        )
        if not accepted:
            return
        if mode == "Visible practice question":
            self.question.setText("Explain the visible practice question step by step and show the reasoning.")
            self.ask_about_screen()
            return
        topic = self.question.text().strip()
        if not topic:
            topic, accepted = QInputDialog.getText(self, "Tests Practice", "What topic should we practice?")
            if not accepted or not topic.strip():
                return
        self.question.clear()
        self._start_productivity("tests", topic.strip())

    def start_dictation(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop the current task before starting dictation")
            return
        arguments = ["-u", str(ROOT / "nova_dictation.py"), "--ui-protocol"]
        device_index = self.device.currentData()
        if device_index is not None:
            arguments.extend(["--device", str(device_index)])
        language = self.language.currentData()
        if language != "auto":
            arguments.extend(["--language", language])
        self.process.setProgram(sys.executable)
        self.process.setArguments(arguments)
        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(ROOT))
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self.process_mode = "dictation"
        self.status.setText("Dictating for 8 seconds…")
        self.process.start()

    def start_ghost_typing(self) -> None:
        dialog = GhostTypingDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        text = dialog.text_box.toPlainText()
        if not text:
            self.status.setText("Ghost Typing cancelled: the text box was empty")
            return
        QApplication.clipboard().setText(text)
        if sys.platform != "win32":
            self.status.setText("Ghost Typing is supported on Windows only")
            return
        self._ghost_text = text
        self._ghost_position = 0
        self.status.setText("Ghost Typing starts in 2 seconds; focus the target window now")
        self.hide()
        QTimer.singleShot(2000, self.type_next_ghost_character)

    @staticmethod
    def _send_key(vk: int = 0, scan: int = 0, flags: int = 0) -> None:
        pointer_type = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

        class KeyboardInput(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.wintypes.WORD),
                ("wScan", ctypes.wintypes.WORD),
                ("dwFlags", ctypes.wintypes.DWORD),
                ("time", ctypes.wintypes.DWORD),
                ("dwExtraInfo", pointer_type),
            ]

        class MouseInput(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.wintypes.LONG),
                ("dy", ctypes.wintypes.LONG),
                ("mouseData", ctypes.wintypes.DWORD),
                ("dwFlags", ctypes.wintypes.DWORD),
                ("time", ctypes.wintypes.DWORD),
                ("dwExtraInfo", pointer_type),
            ]

        class HardwareInput(ctypes.Structure):
            _fields_ = [
                ("uMsg", ctypes.wintypes.DWORD),
                ("wParamL", ctypes.wintypes.WORD),
                ("wParamH", ctypes.wintypes.WORD),
            ]

        class InputUnion(ctypes.Union):
            _fields_ = [("mi", MouseInput), ("ki", KeyboardInput), ("hi", HardwareInput)]

        class Input(ctypes.Structure):
            _anonymous_ = ("payload",)
            _fields_ = [("type", ctypes.wintypes.DWORD), ("payload", InputUnion)]

        event = Input(type=1, ki=KeyboardInput(vk, scan, flags, 0, 0))
        sent = ctypes.windll.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input))
        if sent != 1:
            raise OSError("Windows could not send a keystroke to the active window")

    def type_next_ghost_character(self) -> None:
        if self._ghost_position >= len(self._ghost_text):
            self._ghost_text = ""
            self.show()
            self.raise_()
            self.status.setText("Ghost Typing finished")
            return
        character = self._ghost_text[self._ghost_position]
        try:
            if character == "\n":
                self._send_key(vk=0x0D)
            elif character == "\t":
                self._send_key(vk=0x09)
            elif character != "\r":
                keyup = 0x0002
                unicode_key = 0x0004
                encoded = character.encode("utf-16-le")
                for offset in range(0, len(encoded), 2):
                    code_unit = int.from_bytes(encoded[offset:offset + 2], "little")
                    self._send_key(scan=code_unit, flags=unicode_key)
                    self._send_key(scan=code_unit, flags=unicode_key | keyup)
        except (OSError, AttributeError) as exc:
            self._ghost_text = ""
            self.show()
            self.raise_()
            self.status.setText(f"Ghost Typing stopped: {exc}")
            return

        self._ghost_position += 1
        delay_ms = 45 + ((self._ghost_position * 17) % 31)
        if character in ".,!?;:":
            delay_ms += 120
        elif character == " ":
            delay_ms += 10
        QTimer.singleShot(delay_ms, self.type_next_ghost_character)

    def answer_transcript_questions(self) -> None:
        self.question.setText(
            "Identify the questions in the conversation transcript and give a concise suggested answer to each. "
            "Do not invent personal background details; use placeholders where needed."
        )
        self.send_question()

    def replay_audio(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop the current task before replaying audio")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose encrypted session audio", str(DATA_DIR), "NOVA audio (*.nva)")
        if not path:
            return
        self.process.setProgram(sys.executable)
        self.process.setArguments(["-u", str(ROOT / "nova_playback.py"), "--file", path])
        self.process.setWorkingDirectory(str(ROOT))
        self.process_mode = "playback"
        self.status.setText("Playing saved session audio")
        self.process.start()

    def create_meeting_notes(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop listening before creating notes")
            return
        if not self.transcript_file.is_file() or not read_text(self.transcript_file).strip():
            self.status.setText("No transcript to summarize yet")
            return
        self.response_view.appendPlainText("You: Create and save meeting notes from the transcript")
        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProgram(sys.executable)
        notes_args = ["-u", str(ROOT / "nova_notes.py"), "--ui-protocol"]
        notes_args.extend(["--transcript", str(self.transcript_file)])
        if self.privacy_settings["privacy_mode"]:
            notes_args.append("--privacy-mode")
        if self.profile_id is not None:
            notes_args.extend(["--profile-id", str(self.profile_id)])
        self.process.setArguments(notes_args)
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self.process_mode = "notes"
        self.status.setText("Summarizing transcript and saving notes…")
        self.process.start()

    def open_mini_copilot(self) -> None:
        from nova_mini import MiniCopilot
        if self.mini_dialog is None:
            self.mini_dialog = MiniCopilot(self)
        self.mini_dialog.refresh_mode()
        self.mini_dialog.set_listening(self.process_mode == "session" and self.process.state() == QProcess.ProcessState.Running and not self.is_paused)
        self.mini_dialog.show()
        self.mini_dialog.raise_()
        self.mini_dialog.activateWindow()
        self.mini_dialog.listen_button.setFocus()

    def read_answer_aloud(self) -> None:
        from nova_speech import SpeakDialog
        cursor = self.response_view.textCursor()
        text = cursor.selectedText().replace(chr(0x2029), "\n") or self.response_view.toPlainText()[-3000:]
        if self.speech_dialog is None:
            self.speech_dialog = SpeakDialog(text, self)
        else:
            self.speech_dialog.text.setPlainText(text[:6000])
        self.speech_dialog.show()
        self.speech_dialog.raise_()
        self.speech_dialog.activateWindow()

    def set_shared_audio(self, enabled: bool) -> None:
        if self.process_mode == "session" and self.process.state() == QProcess.ProcessState.Running:
            self.process.write(b"/share-audio\n" if enabled else b"/unshare-audio\n")

    def open_friend_session(self) -> None:
        from nova_share_dialog import ShareDialog
        if self.share_dialog is None:
            self.share_dialog = ShareDialog(self)
        self.share_dialog.show()
        self.share_dialog.raise_()
        self.share_dialog.activateWindow()

    def select_archived_context(self) -> None:
        from nova_memory import list_archived_sessions
        try:
            sessions = list_archived_sessions()
        except Exception as exc:
            self.status.setText(f"Cannot read meeting archive: {exc}")
            return
        labels = ["None"] + [f"Meeting {sid} ? {created}" for sid, created in sessions]
        selection, accepted = QInputDialog.getItem(
            self, "Archived meeting context",
            "Choose a summary for future listening sessions. Cloud providers may receive it.",
            labels, 0, False,
        )
        if accepted:
            index = labels.index(selection)
            self.memory_session_id = sessions[index - 1][0] if index else None
            self.status.setText("Archived context selected" if index else "Archived context cleared")

    def export_session(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop the current task before exporting")
            return
        try:
            content = read_text(self.transcript_file).strip()
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.setText(f"Cannot read session: {exc}")
            return
        if not content:
            self.status.setText("No transcript to export")
            return
        answer = QMessageBox.question(
            self, "Export session",
            "The exported text will be readable by anyone with the file. Review it before sharing. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        filename, _ = QFileDialog.getSaveFileName(self, "Export session", "nova-session.txt", "Text files (*.txt)")
        if filename:
            try:
                Path(filename).write_text(content, encoding="utf-8")
                self.status.setText("Session exported")
            except OSError as exc:
                self.status.setText(f"Export failed: {exc}")

    def open_remote_desktop(self) -> None:
        from nova_remote import RemoteDialog
        if self.remote_dialog is None:
            self.remote_dialog = RemoteDialog(self)
        self.remote_dialog.show()
        self.remote_dialog.raise_()
        self.remote_dialog.activateWindow()

    def ask_about_screen(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Stop listening before asking about the screen")
            return
        prompt = self.question.text().strip() or "Describe what is visible on my screen and answer any visible question."
        kind, accepted = QInputDialog.getItem(self, "Select capture", "Capture source", ["Monitor", "Window"], 0, False)
        if not accepted:
            return
        monitor, window = 1, None
        if kind == "Window":
            from nova_windows import list_windows
            try:
                windows = list_windows()
            except OSError as exc:
                self.status.setText(str(exc))
                return
            if not windows:
                self.status.setText("No visible windows available")
                return
            labels = [f"{title} [{handle}]" for handle, title in windows]
            selection, accepted = QInputDialog.getItem(self, "Select window", "Window", labels, 0, False)
            if not accepted:
                return
            window = windows[labels.index(selection)][0]
        else:
            monitor, accepted = QInputDialog.getInt(
                self, "Select screen", "Monitor number (1 is the primary screen):", 1, 1, 16
            )
            if not accepted:
                return
        self.response_view.appendPlainText(f"You (screen): {prompt}")
        self.question.clear()
        self.status.setText("Hiding briefly to capture the screen…")
        self.hide()
        QTimer.singleShot(350, lambda: self.start_vision_request(prompt, monitor, window))

    def start_vision_request(self, prompt: str, monitor: int = 1, window: int | None = None) -> None:
        environment = self._process_environment()
        environment.insert("PYTHONUTF8", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.setProgram(sys.executable)
        arguments = ["-u", str(ROOT / "nova_vision.py"), "--prompt", prompt, "--monitor", str(monitor), "--ui-protocol",
                     "--transcript", str(self.transcript_file)]
        if window is not None:
            arguments.extend(["--window", str(window)])
        if self.privacy_settings["privacy_mode"]:
            arguments.append("--privacy-mode")
        if self.profile_id is not None:
            arguments.extend(["--profile-id", str(self.profile_id)])
        self.process.setArguments(arguments)
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._had_stderr = False
        self.process_mode = "vision"
        self.status.setText("Capturing screen and asking local vision model…")
        self.process.start()

    def on_started(self) -> None:
        if self.process_mode == "session":
            self.workspace_tabs.setCurrentIndex(1)
        if self.mini_dialog is not None:
            self.mini_dialog.set_listening(self.process_mode == "session")
        if self.process_mode == "session" and self.share_dialog is not None and self.share_dialog.share_audio.isChecked() and self.share_dialog.connected:
            self.set_shared_audio(True)
        if self.process_mode in {"session", "dictation"}:
            label = self._recording_label() if self.process_mode == "session" else "● REC · Dictation"
            self.recording_indicator.setText(label)
            self.recording_indicator.show()
        else:
            self.recording_indicator.hide()
        if self.process_mode == "playback":
            self.status.setText("Playing saved audio")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
        elif self.process_mode == "practice":
            self.status.setText("Mock interview practice")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
        elif self.process_mode == "notes":
            self.status.setText("Creating and saving meeting notes…")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
        elif self.process_mode == "vision":
            self.status.setText("Capturing screen and loading vision model…")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
        elif self.process_mode == "query":
            self.status.setText("Answering from saved transcript…")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
        elif self.process_mode in {"productivity", "dictation"}:
            self.status.setText("NOVA is working…" if self.process_mode == "productivity" else "Recording dictation…")
            self.start_button.setEnabled(True)
            self.stop_button.setEnabled(True)
        else:
            self.status.setText("Starting audio devices…")
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.pause_button.setEnabled(True)
            self.is_paused = False
            self.pause_button.setText("Ⅱ   Pause")

    def on_finished(self, exit_code: int, exit_status) -> None:
        if self.mini_dialog is not None:
            self.mini_dialog.set_listening(False)
        self.recording_indicator.hide()
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.is_paused = False
        self.pause_button.setText("Ⅱ   Pause")
        self.read_stdout()
        self.read_stderr()
        if self._stderr_buffer.strip():
            self.handle_stderr_line(self._stderr_buffer.strip())
            self._stderr_buffer = ""
        if self._streaming_answer:
            if self._streamed_answer_chars == 0:
                self.response_view.insertPlainText("(no response received)\n")
            else:
                self.response_view.insertPlainText("\n")
            self._streaming_answer = False
            self._streamed_answer_chars = 0
        if self.process_mode == "vision":
            self.show()
            self.raise_()
        if self._had_stderr:
            self.status.setText("Error details are shown in NOVA responses")
        elif self.process_mode == "practice":
            self.status.setText("Practice finished" if exit_code == 0 else f"Practice stopped ({exit_code})")
        elif self.process_mode == "notes":
            self.status.setText("Meeting notes saved" if exit_code == 0 else f"Notes stopped ({exit_code})")
        elif self.process_mode == "playback":
            self.status.setText("Playback finished" if exit_code == 0 else "Playback stopped")
        elif self.process_mode == "dictation":
            self.status.setText("Dictation ready" if exit_code == 0 else "Dictation stopped")
        elif self.process_mode == "productivity":
            self.status.setText("NOVA response ready" if exit_code == 0 else f"NOVA task stopped ({exit_code})")
        elif self.process_mode in {"query", "vision"}:
            self.status.setText("Response ready" if exit_code == 0 else f"Query stopped ({exit_code})")
        else:
            self.status.setText("Stopped" if exit_code == 0 else f"Stopped ({exit_code})")
        self.process_mode = None
        cleanup_old_artifacts(retention_days=self.privacy_settings["retention_days"])

    def on_process_error(self, error) -> None:
        self.recording_indicator.hide()
        if self.process_mode == "vision":
            self.show()
            self.raise_()
        self.status.setText(f"Process error: {self.process.errorString()}")
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.pause_button.setEnabled(False)

    def read_stdout(self) -> None:
        data = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._stdout_buffer += data
        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            self.handle_line(line.strip())
        marker = next((m for m in ("NOVA suggestion: ", "NOVA: ") if self._stdout_buffer.startswith(m)), None)
        if marker is not None:
            content = self._stdout_buffer[len(marker):]
            if not self._streaming_answer:
                self.response_view.appendPlainText("NOVA: ")
                self._streaming_answer = True
                self._streamed_answer_chars = 0
            if len(content) > self._streamed_answer_chars:
                self.response_view.insertPlainText(content[self._streamed_answer_chars:])
                self._streamed_answer_chars = len(content)
                self.response_view.verticalScrollBar().setValue(self.response_view.verticalScrollBar().maximum())

    def read_stderr(self) -> None:
        data = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace")
        self._stderr_buffer += data
        while "\n" in self._stderr_buffer:
            line, self._stderr_buffer = self._stderr_buffer.split("\n", 1)
            line = line.strip()
            if line:
                self.handle_stderr_line(line)

    def handle_stderr_line(self, line: str) -> None:
        if "unauthenticated requests to the HF Hub" in line:
            self.response_view.appendPlainText("Whisper download notice: Hugging Face access is unauthenticated. A token is optional.")
            return
        self._had_stderr = True
        self.response_view.appendPlainText(f"LLM error: {line}")

    def handle_line(self, line: str) -> None:
        if not line:
            return
        if line == "@NOVA_BEGIN":
            self.notify_workspace_tab(2)
            if self.mini_dialog is not None:
                self.mini_dialog.append_token("\nLLM: ")
            self._voice_buffer = ""
            if self.process_mode == "vision":
                self.show()
                self.raise_()
            self.response_view.appendPlainText("LLM: ")
            self._streaming_answer = True
            self._streamed_answer_chars = 0
        elif line.startswith("@NOVA_TOKEN "):
            try:
                token = json.loads(line[len("@NOVA_TOKEN "):])
            except json.JSONDecodeError:
                token = ""
            if token:
                if self.mini_dialog is not None:
                    self.mini_dialog.append_token(token)
                self._voice_buffer = (self._voice_buffer + token)[-6000:]
                self.insert_response_stream(token)
                self._streamed_answer_chars += len(token)
        elif line == "@NOVA_END":
            if self.speech_dialog is not None and self.speech_dialog.auto.isChecked():
                self.speech_dialog.speak_text(self._voice_buffer)
            self._voice_buffer = ""
            self.insert_response_stream("\n")
            self._streaming_answer = False
            self._streamed_answer_chars = 0
        elif line.startswith("@NOVA_ERROR "):
            try:
                message = json.loads(line[len("@NOVA_ERROR "):])
            except json.JSONDecodeError:
                message = line[len("@NOVA_ERROR "):]
            if self._streaming_answer:
                self.insert_response_stream("\n")
                self._streaming_answer = False
                self._streamed_answer_chars = 0
            self.response_view.appendPlainText(f"Session error: {message}")
            self.status.setText("Session reported an error")
        elif line.startswith("@NOVA_AUDIO "):
            if self.share_dialog is not None:
                self.share_dialog.share_audio_block(line[len("@NOVA_AUDIO "):])
        elif line == "@NOVA_AUDIO_READY":
            if not self.is_paused:
                self.status.setText("Listening")
        elif line.startswith("@NOVA_LEVELS "):
            if self.process_mode == "session" and not self.is_paused:
                try:
                    levels = json.loads(line[len("@NOVA_LEVELS "):])
                    labels = {"mic": "Mic", "system": "System"}
                    values = [f"{labels[key]} {20 * math.log10(max(1e-6, float(value))):.0f} dB"
                              for key, value in levels.items() if key in labels]
                    if values:
                        self.status.setText("Listening · " + " · ".join(values))
                except (ValueError, TypeError, AttributeError):
                    pass
        elif line.startswith("@NOVA_TRANSCRIPT "):
            try:
                update = json.loads(line[len("@NOVA_TRANSCRIPT "):])
                text = str(update.get("text", ""))
                if text:
                    self.notify_workspace_tab(1)
                if self.share_dialog is not None and text:
                    self.share_dialog.share_line(text)
                if update.get("replace") and self.transcript_view.blockCount() > 0:
                    cursor = self.transcript_view.textCursor()
                    cursor.movePosition(cursor.MoveOperation.End)
                    cursor.select(cursor.SelectionType.BlockUnderCursor)
                    cursor.insertText(text)
                elif text:
                    bar = self.transcript_view.verticalScrollBar()
                    position = bar.value()
                    following = position >= bar.maximum() - 2
                    self.transcript_view.appendPlainText(text)
                    bar.setValue(bar.maximum() if following else position)
            except (json.JSONDecodeError, AttributeError):
                pass
        elif "Heard:" in line:
            self.transcript_view.appendPlainText(line.split("Heard:", 1)[1].strip())
            self.transcript_view.verticalScrollBar().setValue(self.transcript_view.verticalScrollBar().maximum())
        elif line.startswith("NOVA suggestion:"):
            if self._streaming_answer:
                self.response_view.insertPlainText("\n")
                self._streaming_answer = False
                self._streamed_answer_chars = 0
            else:
                self.response_view.appendPlainText("LLM: " + line.split("NOVA suggestion:", 1)[1].strip())
            self.response_view.verticalScrollBar().setValue(self.response_view.verticalScrollBar().maximum())
        elif line.startswith("NOVA:"):
            if self._streaming_answer:
                self.response_view.insertPlainText("\n")
                self._streaming_answer = False
                self._streamed_answer_chars = 0
            else:
                self.response_view.appendPlainText(line)
        elif line.startswith("NOVA error:"):
            self.response_view.appendPlainText(line)
        elif "Question detected" in line:
            self.status.setText("Preparing answer…")
        elif line.startswith("Listening") or line.startswith("Audio source"):
            self.status.setText(line[:80])

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.speech_dialog is not None:
            self.speech_dialog.close()
        if self.remote_dialog is not None and self.remote_dialog.worker is not None:
            self.remote_dialog.disconnect()
            if not self.remote_dialog.worker.wait(6500):
                event.ignore()
                self.status.setText("Waiting for remote desktop to disconnect")
                return
        if self.share_dialog is not None and self.share_dialog.worker is not None:
            if self.share_dialog.audio_receiver:
                self.share_dialog.audio_receiver.stop.set()
                self.share_dialog.audio_receiver.wait(1500)
            self.share_dialog.disconnect()
            if not self.share_dialog.worker.wait(6500):
                event.ignore()
                self.status.setText("Waiting for the friend session to disconnect")
                return
        if self._registered_hotkey_ids:
            QApplication.instance().removeNativeEventFilter(self._hotkey_filter)
            for hotkey_id in self._registered_hotkey_ids:
                ctypes.windll.user32.UnregisterHotKey(None, hotkey_id)
            self._registered_hotkey_ids.clear()
        if sys.platform == "win32":
            set_window_capture_excluded(int(self.winId()), False)
        if self.device_process.state() != QProcess.ProcessState.NotRunning:
            self.device_process.kill()
            self.device_process.waitForFinished(500)
        if self.mic_device_process.state() != QProcess.ProcessState.NotRunning:
            self.mic_device_process.kill()
            self.mic_device_process.waitForFinished(500)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.write(b"/quit\n")
            if not self.process.waitForFinished(1500):
                self.process.terminate()
                if not self.process.waitForFinished(1000):
                    self.process.kill()
        event.accept()
        QTimer.singleShot(0, QApplication.instance().quit)


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("LLM")
    app.setWindowIcon(QIcon(str(ROOT / "installer" / "llm.ico")))
    # Closing a setup dialog must not terminate the floating Tool window.
    app.setQuitOnLastWindowClosed(False)
    window = NovaOverlay()
    guard = DialogStackGuard(window)
    app.installEventFilter(guard)
    window.show()
    window.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    window.setFocus()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
