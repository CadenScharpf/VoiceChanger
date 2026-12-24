"""Opt-in voice download tests using only a fake network and isolated library."""

import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel

from voicechanger import catalog, library

PAYLOAD = b"model" * 60_000


class Reply(io.BytesIO):
    def __init__(
        self, data=PAYLOAD, *, status=200, url="https://us.aws.cdn.hf.co/model", length=None
    ):
        super().__init__(data)
        self.status = status
        self.headers = {} if length is None else {"Content-Length": str(length)}
        self.url = url

    def geturl(self):
        return self.url


class VoiceDownload(unittest.TestCase):
    def setUp(self):
        work = Path(__file__).resolve().parents[1] / "work"
        work.mkdir(exist_ok=True)
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir=work)))
        self.install = Mock()
        self.enterContext(
            patch.multiple(
                library, HOME=self.home, LIBRARY=self.home / "voices", install=self.install
            )
        )
        self.enterContext(
            patch.multiple(catalog, LENGTH=len(PAYLOAD), SHA256=hashlib.sha256(PAYLOAD).hexdigest())
        )
        self.open = self.enterContext(patch.object(catalog, "build_opener")).return_value.open
        self.open.return_value = Reply()
        self.steps = []

    def tearDown(self):
        self.assertEqual(list(self.home.iterdir()), [])

    def test_installs_only_verified_copy_inside_private_directory(self):
        result = {"path": "local", "name": catalog.LABEL}

        def import_file(source, **kwargs):
            self.assertEqual(source.parent.parent, self.home)
            self.assertEqual(source.name, "Fp231.pth")
            self.assertEqual(source.read_bytes(), PAYLOAD)
            self.assertEqual(kwargs["label"], catalog.LABEL)
            self.assertFalse(kwargs["index"])
            self.assertIs(kwargs["cancelled"], cancelled)
            return result

        cancelled = Mock(return_value=False)
        self.install.side_effect = import_file
        self.open.return_value = Reply(length=len(PAYLOAD))
        self.assertIs(catalog.fetch(self.steps.append, cancelled), result)
        self.assertEqual(self.open.call_args.args[0].full_url, catalog.URL)
        self.assertIn("/resolve/" + catalog.REVISION + "/", catalog.URL)
        percentages = [s for s in self.steps if s.endswith("%")]
        self.assertGreaterEqual(len(percentages), 2)
        self.assertTrue(percentages[-1].endswith("100%"))

    def test_refuses_truncated_oversized_modified_or_partial_responses(self):
        for reply in (
            Reply(PAYLOAD[:-1]),
            Reply(PAYLOAD + b"!"),
            Reply(b"!" + PAYLOAD[1:]),
            Reply(length=42),
            Reply(status=206),
            Reply(url="https://invalid.example"),
        ):
            with self.subTest(response=reply), self.assertRaises(ValueError):
                self.open.return_value = reply
                catalog.fetch(self.steps.append, lambda: False)
            self.install.assert_not_called()

    def test_rejects_downgrade_or_foreign_redirect_before_following(self):
        for url in (
            "http://huggingface.co/voice",
            "https://fakehuggingface.co/voice",
            "https://cdn.hf.co.example/",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                catalog._Redirect().redirect_request(None, None, 302, "", {}, url)

    def test_cancellation_before_open_and_while_reading(self):
        with self.assertRaises(InterruptedError):
            catalog.fetch(self.steps.append, lambda: True)
        self.open.assert_not_called()
        with self.assertRaises(InterruptedError):
            catalog.fetch(self.steps.append, lambda: any(s.endswith("%") for s in self.steps))
        self.assertTrue(self.open.return_value.closed)
        self.install.assert_not_called()

    def test_network_failure(self):
        self.open.side_effect = URLError("offline")
        with self.assertRaisesRegex(RuntimeError, "connection"):
            catalog.fetch(self.steps.append, lambda: False)
        self.install.assert_not_called()

    def test_cancelling_after_verification_prevents_import(self):
        with self.assertRaises(InterruptedError):
            catalog.fetch(self.steps.append, lambda: any("verified" in s for s in self.steps))
        self.install.assert_not_called()

    def test_failed_import_also_discards_transfer(self):
        self.install.side_effect = ValueError("invalid")
        with self.assertRaisesRegex(ValueError, "invalid"):
            catalog.fetch(self.steps.append, lambda: False)
        self.install.assert_called_once()


class Confirmation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_source_and_explicit_acceptance_no_connection(self):
        def inspect_dialog(dialog):
            labels = dialog.findChildren(QLabel)
            self.assertTrue(
                any(
                    catalog.SOURCE in label.text() and label.openExternalLinks() for label in labels
                )
            )
            self.assertTrue(any("speaker consent" in label.text() for label in labels))
            box = dialog.findChild(QDialogButtonBox)
            self.assertTrue(box.button(QDialogButtonBox.StandardButton.Cancel).isDefault())
            return QDialog.DialogCode.Rejected

        with patch.object(catalog, "build_opener") as opener:
            with patch.object(QDialog, "exec", inspect_dialog):
                self.assertFalse(catalog.confirm(None))
            with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Accepted):
                self.assertTrue(catalog.confirm(None))
            opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
