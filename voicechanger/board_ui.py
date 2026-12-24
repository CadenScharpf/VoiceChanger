"""The soundboard controls share the app's selected devices and routing rules."""

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .board import FORMATS, PAD_COUNT

COLORS = ("#bba3ff", "#70dfc9", "#8bbcff", "#f8b2ad")


def _label(text, kind="sub"):
    item = QLabel(text)
    item.setObjectName(kind)
    item.setTextFormat(Qt.TextFormat.PlainText)
    return item


def _button(text, fn):
    btn = QPushButton(text)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(fn)
    return btn


def _paths(event):
    return [
        Path(url.toLocalFile())
        for url in event.mimeData().urls()
        if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in FORMATS
    ]


def _trim_box(value, maximum):
    box = QDoubleSpinBox()
    box.setDecimals(3)
    box.setRange(0, math.ceil(maximum * 1000) / 1000)
    box.setSingleStep(0.05)
    box.setSuffix(" s")
    box.setValue(value)
    return box


class Tile(QAbstractButton):
    def __init__(self, page, index):
        super().__init__(page)
        self.page = page
        self.index = index
        self.accent = QColor(COLORS[index % 4])
        self.progress = None
        self.setMinimumSize(114, 74)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.more = QToolButton(self)
        self.more.setText("•••")
        self.more.setFixedSize(32, 24)
        self.more.setAccessibleName(f"Pad {index + 1} options")
        self.more.setToolTip("Preview, edit, bind a key or remove")
        self.more.clicked.connect(self.menu)
        self.clicked.connect(lambda: page.press(index))

    def sizeHint(self):
        return QSize(145, 96)

    def resizeEvent(self, event):
        self.more.move(self.width() - 40, 6)

    def menu(self):
        self.page.menu(self.index, self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def contextMenuEvent(self, event):
        self.page.menu(self.index, event.globalPos())

    def dragEnterEvent(self, event):
        if _paths(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.page.enqueue(_paths(event), self.index)
        event.acceptProposedAction()

    def refresh(self):
        pad = self.page.board.pads[self.index]
        self.more.setVisible(pad.loaded or self.underMouse() or self.hasFocus())
        key = self.page.keys.get(self.index, "")
        text = pad.name if pad.loaded else "Add clip"
        self.setAccessibleName(f"Pad {self.index + 1}, {text}, {key}")
        self.setToolTip(f"{text}  {key}\nUse ••• to preview privately or edit.")
        self.update()

    def enterEvent(self, event):
        self.more.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.more.setVisible(self.page.board.pads[self.index].loaded or self.hasFocus())

    def paintEvent(self, event):
        pad = self.page.board.pads[self.index]
        busy = self.index in self.page.pending
        active = self.progress is not None
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        box = QRectF(1, 1, w - 2, h - 2)
        fill = QColor("#202431" if pad.loaded else "#181b24")
        edge = QColor("#35394a")
        if active or self.hasFocus() or self.underMouse():
            edge = self.accent
            fill = QColor("#2b3041")
        if self.isDown():
            fill = QColor("#393652")
        p.setBrush(fill)
        pen = QPen(edge, 1.5 if active or self.hasFocus() else 1)
        if not pad.loaded and not busy:
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(box, 12, 12)
        font = p.font()

        def text(rect, value, color, size, bold=False, align=Qt.AlignmentFlag.AlignLeft):
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(color))
            line = p.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, rect.width())
            p.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter, line)

        badge = f"{self.index + 1:02d}"
        text(QRect(13, 6, 22, 21), badge, self.accent if pad.loaded else "#959cb1", 12, True)
        key = self.page.keys.get(self.index, "")
        if key:
            text(QRect(38, 6, w - 80, 21), key, "#b6bbcf", 11)
        name = (
            "Importing…"
            if busy
            else pad.name
            if pad.loaded
            else "Add clip"
            if self.underMouse()
            else "+"
        )
        text(
            QRect(13, h // 2 - 12, w - 24, 23),
            name,
            "#f0effa" if pad.loaded else "#9ea4bc" if self.underMouse() else "#70778e",
            22 if name == "+" else 15,
            pad.loaded,
            Qt.AlignmentFlag.AlignLeft if pad.loaded else Qt.AlignmentFlag.AlignHCenter,
        )
        if pad.loaded:
            detail = f"{pad.end - pad.start:.2f} s" + ("    Loop" if pad.loop else "")
            text(QRect(13, h - 30, w - 55, 19), detail, "#b3b9cd", 12)
            p.setBrush(self.accent)
            p.setPen(Qt.PenStyle.NoPen)
            if active:
                p.drawRoundedRect(QRectF(12, h - 7, max(3, (w - 24) * self.progress), 3), 1.5, 1.5)
                for j, height in enumerate((7, 13, 9, 5)):
                    p.drawRoundedRect(
                        QRectF(w - 29 + j * 4, h - 21 - height / 2, 2.5, height), 1, 1
                    )
            else:
                from PySide6.QtCore import QPointF

                p.drawPolygon(
                    QPolygonF(
                        [QPointF(w - 24, h - 26), QPointF(w - 24, h - 16), QPointF(w - 15, h - 21)]
                    )
                )
        p.end()


class BoardPage(QWidget):
    def __init__(self, board, trigger, stop_all, bind, parent=None):
        super().__init__(parent)
        self.board, self.trigger, self.stop_all, self.bind = board, trigger, stop_all, bind
        self.keys = {}
        self.pending = {}
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ClipImport")
        self.setAcceptDrops(True)
        self.setStyleSheet("""
            QToolButton {font: bold 11px 'Segoe UI'; color:#b9bcd0; border:0; border-radius:5px;}
            QToolButton:hover {background:#41465b; color:#fff;}
            QCheckBox {font-size:13px; spacing:6px;}
            QCheckBox::indicator {width:14px;height:14px;border-radius:5px;border:1px solid #52596b;background:#262a38;}
            QCheckBox::indicator:checked {background:#70dfc9; border:3px solid #27534d;width:10px;height:10px;}
            QPushButton#addclip {background:#b7a0ff;color:#16122a;border-color:#b7a0ff;}
            QPushButton#addclip:hover {background:#cfbcff;}
            QPushButton#endclips {background:#34212c;color:#ffacbd;border-color:#553340;}
            QPushButton#endclips:hover {background:#55283b;}
            QDoubleSpinBox {background:#252a35; border:1px solid #3a4051;border-radius:6px;padding:5px;}
        """)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(10)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(14)
        self.add = _button("+  Add clips", lambda: self.pick())
        self.add.setObjectName("addclip")
        self.stop = _button("Stop clips", stop_all)
        self.stop.setObjectName("endclips")
        self.hear = QCheckBox("Headphones")
        self.hear.setChecked(board.monitor)
        self.hear.setToolTip("Play triggered clips on your selected headphones.")
        self.send = QCheckBox("Discord")
        self.send.setChecked(board.send_enabled)
        self.send.setToolTip("Include new clips only while Send to Discord is active.")
        for toggle in (self.hear, self.send):
            toggle.toggled.connect(self.change_routes)
        toolbar.addWidget(self.add)
        self.local_volume = self._slider(toolbar, self.hear, "local_volume")
        self.send_volume = self._slider(toolbar, self.send, "send_volume")
        toolbar.addWidget(self.stop)
        stack.addLayout(toolbar)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.tiles = [Tile(self, i) for i in range(PAD_COUNT)]
        for i, tile in enumerate(self.tiles):
            grid.addWidget(tile, i // 4, i % 4)
        stack.addLayout(grid, 1)
        self.note = _label(board.warning or "Drop a WAV, MP3 or OGG onto any pad.")
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        footer = QHBoxLayout()
        footer.addWidget(self.note, 1)
        self.master = self._slider(footer, _label("Master"), "volume")
        self.master.setMinimumWidth(132)
        self.master.setToolTip("Adjust both headphone and Discord clip levels.")
        self.sliders = (self.master, self.local_volume, self.send_volume)
        self.save_volume = False
        stack.addLayout(footer)
        self.refresh({})

    def _slider(self, layout, label, attribute):
        group = QHBoxLayout()
        group.setSpacing(8)
        group.addWidget(label)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setAccessibleName(f"{label.text()} clip volume")
        slider.setRange(0, 100)
        slider.setMinimumWidth(65)
        slider.setMaximumWidth(240)
        slider.setValue(round(getattr(self.board, attribute) * 100))
        value = _label(f"{slider.value()}%", "number")
        value.setFixedWidth(43)

        def adjust(level):
            value.setText(f"{level}%")
            setattr(self.board, attribute, level / 100)
            self.save_volume = True

        slider.valueChanged.connect(adjust)
        group.addWidget(slider, 1)
        group.addWidget(value)
        layout.addLayout(group)
        return slider

    def notify(self, message):
        self.note.setToolTip(message)
        self.note.setText(
            self.note.fontMetrics().elidedText(
                message, Qt.TextElideMode.ElideRight, max(460, self.note.width())
            )
        )

    def change_routes(self):
        try:
            self.board.routes(self.hear.isChecked(), self.send.isChecked())
        except OSError as exc:
            self.notify(str(exc))
            return
        self.notify(
            "Clips reach Discord only while sending. Private previews always use headphones."
            if self.send.isChecked()
            else "Clips won’t be sent to Discord."
        )

    def refresh(self, keys):
        self.keys = dict(keys)
        for tile in self.tiles:
            tile.refresh()

    def tick(self):
        if self.save_volume and not any(s.isSliderDown() for s in self.sliders):
            self.save_volume = False
            try:
                self.board.save()
            except OSError as exc:
                self.notify(str(exc))
        for i, job in list(self.pending.items()):
            if job.done():
                del self.pending[i]
                try:
                    self.board.put(i, job.result())
                    self.notify(
                        f"Pad {i + 1:02d}  ·  {self.board.pads[i].name}   /   Use ••• for a private preview."
                    )
                except (ImportError, RuntimeError, ValueError, OSError, MemoryError) as exc:
                    self.notify(f"Could not import pad {i + 1:02d}. {exc}")
                self.tiles[i].refresh()
        progress = self.board.progress()
        for tile in self.tiles:
            position = progress.get(tile.index)
            if position != tile.progress:
                tile.progress = position
                tile.update()

    def shutdown(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

        # A decode already in progress owns its staged copy until committed.
        def cleanup(job):
            if not job.cancelled() and not job.exception():
                self.board.discard(job.result())

        for job in self.pending.values():
            job.add_done_callback(cleanup)
        self.pending.clear()
        if self.save_volume:
            try:
                self.board.save()
            except OSError:
                pass

    def dragEnterEvent(self, event):
        if _paths(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.enqueue(_paths(event))
        event.acceptProposedAction()

    def pick(self, index=None):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Add soundboard clips",
            "",
            "Audio (" + " ".join("*" + ext for ext in FORMATS) + ")",
        )
        self.enqueue([Path(p) for p in paths], index)

    def empty_pads(self):
        return [
            i for i, pad in enumerate(self.board.pads) if not pad.loaded and i not in self.pending
        ]

    def add_recording(self, index, name, samples):
        if index not in self.empty_pads():
            raise ValueError("Choose another empty pad.")
        self.board.add_recording(index, name, samples)
        self.tiles[index].refresh()
        self.notify(f"Pad {index + 1:02d} saved. Use ••• to trim or preview your recording.")

    def _removal_note(self, index):
        if self.board.pads[index].filename:
            return "Your original file will stay in place."
        return "This deletes the recording saved from Mic check."

    def enqueue(self, files, index=None):
        if not files:
            return
        empty = self.empty_pads()
        if index is not None:
            if index in self.pending:
                return self.notify("This pad is already importing.")
            if (
                self.board.pads[index].loaded
                and QMessageBox.question(
                    self,
                    "Replace clip",
                    f"Replace the clip on pad {index + 1:02d}? {self._removal_note(index)}",
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            empty = [index] + [i for i in empty if i > index] + [i for i in empty if i < index]
        if len(files) > len(empty):
            return self.notify(
                f"{len(empty)} free pads. Select fewer files or use ••• to replace a clip."
            )
        for i, path in zip(empty, files):
            self.pending[i] = self.pool.submit(self.board.prepare, path)
            self.tiles[i].update()
        self.notify("Importing clips on this PC…")

    def press(self, index):
        if index in self.pending:
            return
        if not self.board.pads[index].loaded:
            self.pick(index)
        else:
            self.trigger(index)

    def menu(self, index, position):
        if index in self.pending:
            return
        pad = self.board.pads[index]
        menu = QMenu(self)
        if pad.loaded:
            menu.addAction("Preview in headphones", lambda: self.trigger(index, preview=True))
            menu.addAction("Stop this pad", lambda: self.board.stop(index))
            menu.addAction("Edit clip…", lambda: self.edit(index))
        menu.addAction("Set shortcut…", lambda: self.bind(index))
        menu.addAction("Replace clip…" if pad.loaded else "Add clip…", lambda: self.pick(index))
        if pad.loaded:
            menu.addSeparator()
            menu.addAction("Remove clip…", lambda: self.remove(index))
        menu.exec(position)
        menu.deleteLater()

    def remove(self, index):
        if (
            QMessageBox.question(
                self,
                "Remove clip",
                f"Clear pad {index + 1:02d}? {self._removal_note(index)}",
            )
            == QMessageBox.StandardButton.Yes
        ):
            try:
                self.board.remove(index)
                self.tiles[index].refresh()
                self.notify(f"Pad {index + 1:02d} cleared.")
            except OSError as exc:
                self.notify(str(exc))

    def edit(self, index):
        pad = self.board.pads[index]
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit pad {index + 1:02d}")
        dialog.setMinimumWidth(390)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)
        source = pad.filename[:38] or "Mic check recording"
        summary = _label(f"{source}    /    {pad.duration:.3f} s")
        layout.addWidget(summary)
        form = QFormLayout()
        form.setSpacing(12)
        name = QLineEdit(pad.name)
        name.setMaxLength(64)
        start, end = _trim_box(pad.start, pad.duration), _trim_box(pad.end, pad.duration)
        gain = QDoubleSpinBox()
        gain.setDecimals(0)
        gain.setRange(0, 200)
        gain.setValue(pad.gain * 100)
        gain.setSuffix(" %")
        loop = QCheckBox("Loop until stopped")
        loop.setChecked(pad.loop)
        for text, item in (
            ("Clip name", name),
            ("Start", start),
            ("End", end),
            ("Volume", gain),
            ("", loop),
        ):
            form.addRow(text, item)
        layout.addLayout(form)
        warning = _label("Trimming only changes playback.")
        layout.addWidget(warning)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )

        def save():
            try:
                finish = pad.duration if end.value() >= round(pad.duration, 3) else end.value()
                self.board.edit(
                    index,
                    name=name.text(),
                    start=start.value(),
                    end=finish,
                    gain=gain.value() / 100,
                    loop=loop.isChecked(),
                )
            except (ValueError, OSError) as exc:
                warning.setText(str(exc))
                return
            self.tiles[index].refresh()
            dialog.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()
