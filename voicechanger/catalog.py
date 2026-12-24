"""Optional user-initiated download, verified before the offline importer sees it."""

import hashlib
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import library

SOURCE = "https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample"
REVISION = "005c2f948ee9dafd7e3aa7f261b4c3a24beebeef"
URL = f"{SOURCE}/resolve/{REVISION}/F/p231/Fp231.pth"
LENGTH = 55_193_241
SHA256 = "26d3c122a6429a0a1925cb12098408b9d41967089e08098b95a7b4f593e2e372"
LABEL = "English · VCTK p231"


def confirm(parent):
    """Display the third-party source without initiating a network request."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

    dialog = QDialog(parent)
    dialog.setWindowTitle("Download English voice")
    dialog.setFixedWidth(470)
    col = QVBoxLayout(dialog)
    col.setContentsMargins(22, 20, 22, 20)
    col.setSpacing(14)
    title = QLabel(LABEL)
    title.setObjectName("head")
    col.addWidget(title)
    source = QLabel(
        "RVC v2 &nbsp; / &nbsp; 55.2 MB &nbsp; / &nbsp; No index<br><br>"
        f'<a style="color:#c7b4ff" href="{SOURCE}">Nekochu on Hugging Face</a>'
        "<br>"
        '<a style="color:#c7b4ff" href="https://datashare.ed.ac.uk/items/'
        '30e7453c-9ea8-48b4-8e18-f96d0dc62928">University of Edinburgh VCTK corpus</a>'
    )
    source.setOpenExternalLinks(True)
    source.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    col.addWidget(source)
    for message in (
        (
            "The Apache 2.0 license on the model card does not establish speaker consent. "
            "Check that you have permission for your intended use before downloading."
        ),
        "The app downloads the model from Hugging Face, verifies it and prepares a local copy. Conversion works offline.",
    ):
        note = QLabel(message)
        note.setWordWrap(True)
        col.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    download = buttons.addButton("Download voice", QDialogButtonBox.ButtonRole.AcceptRole)
    download.setObjectName("primary")
    download.setAutoDefault(False)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    col.addWidget(buttons)
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()


def _check_source(url):
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not (
        host == "huggingface.co" or host.endswith((".huggingface.co", ".hf.co"))
    ):
        raise ValueError("Unrecognized voice download location. Download stopped.")


class _Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_source(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(progress, cancelled):
    """Run on the import task pool only after confirm() returns True."""

    def check_cancel():
        if cancelled():
            raise InterruptedError("Cancelled")

    check_cancel()
    _check_source(URL)
    library.HOME.mkdir(parents=True, exist_ok=True)
    progress("Connecting to Hugging Face…")
    with tempfile.TemporaryDirectory(dir=library.HOME, prefix=".download-") as tmp:
        source = Path(tmp) / "Fp231.pth"
        digest = hashlib.sha256()
        size = 0
        last_percent = -1
        try:
            request = Request(URL, headers={"Accept-Encoding": "identity"})
            with build_opener(_Redirect()).open(request, timeout=12) as reply:
                _check_source(reply.geturl())
                declared = reply.headers.get("Content-Length")
                if reply.status != 200 or (declared is not None and declared != str(LENGTH)):
                    raise ValueError("Unexpected voice file length. Nothing was installed.")
                with source.open("xb") as out:
                    while True:
                        check_cancel()
                        block = reply.read(min(256 * 1024, LENGTH - size + 1))
                        if not block:
                            break
                        size += len(block)
                        if size > LENGTH:
                            raise ValueError("The voice file is too large. Nothing was installed.")
                        digest.update(block)
                        out.write(block)
                        percent = size * 100 // LENGTH
                        if percent != last_percent:
                            progress(f"Downloading {LABEL}    ·    {percent}%")
                            last_percent = percent
        except (URLError, TimeoutError, ConnectionError, HTTPException) as exc:
            raise RuntimeError(
                "Could not download the voice. Check your connection and retry."
            ) from exc
        check_cancel()
        if size != LENGTH or digest.hexdigest() != SHA256:
            raise ValueError("Voice download failed verification. Nothing was installed.")
        progress("Voice verified. Preparing the local model…")
        check_cancel()
        return library.install(
            source, label=LABEL, index=False, progress=progress, cancelled=cancelled
        )
