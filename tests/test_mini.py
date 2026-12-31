import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication, QCheckBox, QWidget
from nova_mini import MiniCopilot


class MiniCopilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_mode_and_capture_setting(self):
        owner = QWidget()
        owner.auto_answer = QCheckBox(owner)
        owner.auto_answer.setChecked(True)
        owner.process = QProcess(owner)
        owner.privacy_settings = {"exclude_from_capture": True}
        owner.start_session = owner.toggle_pause = owner.stop_session = lambda: None
        owner.toggle_listening_shortcut = lambda: None
        mini = MiniCopilot(owner)
        mini.change_mode()
        self.assertFalse(owner.auto_answer.isChecked())
        self.assertEqual(mini.mode.text(), "Mode: Manual")
        with patch("nova_mini.set_window_capture_excluded", return_value=(True, "ok")) as capture:
            mini.show()
            mini.refresh_capture_exclusion()
            self.assertTrue(mini.capture_exclusion_active)
            self.assertTrue(capture.call_args.args[1])
        mini.close()
        owner.close()
