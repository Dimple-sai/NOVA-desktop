import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import nova_overlay as overlay


class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.capture = MagicMock()
        self.capture.__enter__.return_value = self.capture
        self.capture.monitors = [{}, {"width": 2, "height": 2}]
        self.capture.grab.return_value = SimpleNamespace(rgb=bytes([80, 120, 160] * 4), size=(2, 2))
        patches = [
            patch("mss.MSS", return_value=self.capture),
            patch.object(overlay.sys, "platform", "test"),
            patch.object(overlay.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False),
            patch.object(overlay, "cleanup_old_artifacts"),
            patch.object(overlay.QTimer, "singleShot"),
            patch.object(overlay, "set_window_capture_excluded", return_value=(True, "ok")),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.window = overlay.NovaOverlay()
        self.addCleanup(self.window.close)

    def test_snapshot_is_in_memory_and_protected(self):
        self.window.capture_snapshot(1)
        self.assertFalse(self.window.snapshot_preview.original.isNull())
        self.assertTrue(self.window._snapshot_protected)
        self.assertTrue(self.window.snapshot_save.isEnabled())
        self.window.workspace_tabs.setCurrentIndex(3)
        self.window.workspace_tabs.setCurrentIndex(0)
        self.assertFalse(self.window._snapshot_protected)

    def test_preview_is_cleared_if_exclusion_fails(self):
        with patch.object(overlay, "set_window_capture_excluded", return_value=(False, "denied")):
            self.window.capture_snapshot(1)
        self.assertTrue(self.window.snapshot_preview.original.isNull())
        self.assertFalse(self.window.snapshot_save.isEnabled())
