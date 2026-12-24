"""Hidden Qt soundboard tests. No real file imports or streams."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import QApplication

from tests.test_board import pad
from voicechanger.board import Board
from voicechanger.board_ui import BoardPage


class PadControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        home = Path(__file__).resolve().parents[1] / "work"
        home.mkdir(exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=home)))
        self.board = Board(root, defaults=root)
        self.trigger = Mock()
        self.stop = Mock()
        self.bind = Mock()
        self.page = BoardPage(self.board, self.trigger, self.stop, self.bind)
        self.page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.page.resize(860, 405)
        self.page.show()
        self.addCleanup(self.page.close)
        self.addCleanup(self.page.shutdown)
        self.app.processEvents()

    def test_async_import_and_play(self):
        p = self.page
        with patch.object(self.board, "prepare", return_value=pad()):
            p.enqueue([Path("dummy.mp3")], index=5)
            p.pending[5].result(timeout=2)
            p.tick()
        self.assertTrue(self.board.pads[5].loaded)
        p.refresh({5: "Ctrl+1"})
        self.assertIn("Ctrl+1", p.tiles[5].accessibleName())
        p.tiles[5].click()
        self.trigger.assert_called_once_with(5)
        p.stop.click()
        self.stop.assert_called_once()
        self.assertTrue(p.rect().contains(p.tiles[-1].geometry()))

    def test_master_and_route_toggles_apply_immediately(self):
        self.page.master.setValue(34)
        self.page.hear.click()
        self.page.send.click()
        self.assertEqual(self.board.volume, 0.34)
        self.assertFalse(self.board.monitor or self.board.send_enabled)

    def test_saved_take_refreshes_one_pad_without_interrupting_pending_imports(self):
        p = self.page
        with patch.object(self.board, "prepare", return_value=pad()):
            p.enqueue([Path("other.wav")], index=2)
            p.pending[2].result(timeout=2)
            self.assertNotIn(2, p.empty_pads())
            with self.assertRaisesRegex(ValueError, "empty"):
                p.add_recording(2, "Take", pad().samples)
            p.add_recording(7, "Take", pad().samples)
            self.assertNotIn(7, p.empty_pads())
            self.assertIn("Take", p.tiles[7].accessibleName())
            self.assertIn("recording", p._removal_note(7))
            self.trigger.assert_not_called()
            p.tick()
            self.assertEqual(self.board.pads[2].name, "Test")
            self.assertEqual(self.board.pads[7].name, "Take")

    def test_ogg_drop_into_a_specific_pad(self):
        event = Mock()
        path = self.board.folder / "clip.OGG"
        event.mimeData.return_value.urls.return_value = [QUrl.fromLocalFile(str(path))]
        with patch.object(self.page, "enqueue") as enqueue:
            self.page.tiles[4].dropEvent(event)
            enqueue.assert_called_once_with([path], 4)
            event.acceptProposedAction.assert_called_once()

    def test_independent_sliders_and_saved_settings(self):
        p = self.page
        p.local_volume.setValue(20)
        self.assertEqual(self.board.local_volume, 0.2)
        self.assertEqual(self.board.send_volume, 1)
        p.send_volume.setValue(68)
        p.tick()
        restored = Board(self.board.folder.parent)
        self.assertEqual(restored.local_volume, 0.2)
        self.assertEqual(restored.send_volume, 0.68)
        self.assertEqual(restored.volume, 1)
        self.assertLessEqual(p.width(), 860)
        self.assertLessEqual(p.height(), 405)
        for control in (*p.sliders, p.tiles[-1]):
            self.assertTrue(p.rect().contains(control.geometry()))

    def test_failed_import_remains_empty(self):
        with patch.object(self.board, "prepare", side_effect=RuntimeError("bad clip")):
            self.page.enqueue([Path("dummy.wav")])
            self.page.pending[0].exception(timeout=2)
            self.page.tick()
        self.assertIn("bad clip", self.page.note.text())
        self.assertFalse(self.board.pads[0].loaded)
        self.trigger.assert_not_called()
