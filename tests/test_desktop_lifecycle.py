"""Exercise the desktop modal lifecycle without recording or calling a cloud API."""
import os
import subprocess
import sys
import unittest
from pathlib import Path


class DesktopLifecycleTest(unittest.TestCase):
    def test_profile_dialog_then_worker_keeps_desktop_alive(self):
        script = r'''
import sys
from unittest.mock import patch
from PySide6.QtCore import QTimer, QProcess
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from nova_overlay import NovaOverlay, DialogStackGuard, WorkerProcess
from nova_profile_dialog import SessionSetupDialog, ProfileEditorDialog

app = QApplication([])
app.setQuitOnLastWindowClosed(False)
seen = []
with patch.object(NovaOverlay, 'refresh_audio_devices'), \
     patch.object(DialogStackGuard, 'set_topmost'), \
     patch('nova_profile_dialog.list_profiles', return_value=[]), \
     patch('nova_profile_dialog.save_profile', return_value=1), \
     patch('nova_profile_dialog.get_profile', return_value={'id': 1, 'name': 'Test'}):
    window = NovaOverlay()
    guard = DialogStackGuard(window)
    app.installEventFilter(guard)
    window.show()
    window.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    window.setFocus()
    app.processEvents()
    with patch.object(window, 'toggle_listening_shortcut') as shortcut:
        QTest.keyClick(window, Qt.Key.Key_Space)
        assert shortcut.call_count == 1, 'Space did not activate listening shortcut'
    def save_editor():
        dialog = app.activeModalWidget()
        if isinstance(dialog, ProfileEditorDialog):
            dialog.name.setText('Test')
            dialog.save()
            seen.append('saved')
    def finish_setup():
        dialog = app.activeModalWidget()
        if isinstance(dialog, SessionSetupDialog):
            QTimer.singleShot(0, save_editor)
            dialog.configure_profile()
            dialog.accept()
            seen.append('accepted')
    def start():
        QTimer.singleShot(0, finish_setup)
        window.start_session()
    def worker_start(process):
        process.setProgram(sys.executable)
        QProcess.setArguments(process, ['-c', "import time; print('Listening', flush=True); time.sleep(2)"])
        QProcess.start(process)
    def verify():
        seen.append('visible' if window.isVisible() else 'hidden')
        seen.append('listening' if window.status.text() == 'Listening' else window.status.text())
        window.close()
        app.quit()
    with patch.object(WorkerProcess, 'start', worker_start):
        QTimer.singleShot(0, start)
        QTimer.singleShot(1000, verify)
        app.exec()
assert seen == ['saved', 'accepted', 'visible', 'listening'], seen
'''
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run([sys.executable, "-c", script],
                                cwd=Path(__file__).resolve().parents[1], env=env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
