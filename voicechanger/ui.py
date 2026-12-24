"""Local Windows voice changer. Routes stay disarmed until the user presses a button."""

import hashlib
import json
import math
import queue
import shutil
import subprocess
import sys
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import (
    QEvent,
    QFileSystemWatcher,
    QRectF,
    QSize,
    QStandardPaths,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .audio import Live, devices, stream_options
from .board import Board
from .board_ui import BoardPage
from .desktop import (
    DEFAULT_KEYS,
    BindDialog,
    GameOverlay,
    WindowsHooks,
    install_tray,
    login,
    parse_key,
)
from .effects import EFFECTS, EffectRuntime, passes_natural, pitch_range
from .icons import DeviceBox, symbol
from .library import HOME, install, metadata, title, voices, write_json
from .quality import assess_buffer, limit_mix
from .routecheck import CableCheck
from .runtime import BLOCKS, MS, Runtime
from .tiles import VoiceTile, artwork

STYLE = """
QWidget {color:#eceef5; font: 14px 'Segoe UI';}
QMainWindow, QDialog, #base {background:#111319;}
QLabel {background:transparent;}
QLabel#brand {font-size:20px; font-weight:700;}
QLabel#sub {color:#a1a6b9; font-size:13px;}
QLabel#section {color:#bcbfd0; font-size:12px; font-weight:600; letter-spacing:1px;}
QLabel#number {color:#d8caff; font-weight:600;}
QFrame#card {background-color:#1b1e27; border:1px solid #2b2e39; border-radius:15px;}
QComboBox, QLineEdit, QPushButton, QDialogButtonBox QPushButton {
 background:#282c38; border:1px solid #383c49; padding:8px 14px; border-radius:8px; font-weight:600; min-height:20px;}
QComboBox {font-weight:400; padding-right:22px; background:#1c202a;}
QComboBox:hover, QPushButton:hover {background:#373b4c; border-color:#52586e;}
QComboBox::drop-down {width:24px; border:0px;}
QComboBox QAbstractItemView,QMenu {background:#222633; color:#fff; selection-background-color:#514582; padding:6px; border:1px solid #44475b;}
QMenu::item {padding:8px 18px;}
QMenu::item:selected {background:#514582;}
QPushButton:pressed {background:#474158;}
QPushButton#primary {background:#b7a0ff; color:#141124; border:0; padding:12px;}
QPushButton#primary:hover {background:#cfbcff;}
QPushButton#primary:checked {background:#6ce3cb;}
QPushButton#preview:checked {background:#554388;}
QPushButton#stop {color:#ff9aa8; background:#38222c; border-color:#553340;}
QPushButton#stop:hover, QPushButton#mute:checked {background:#703246;}
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled {background:#222531; color:#757a8a; border-color:#303443;}
QSlider {min-height:20px;}
QSlider::groove:horizontal {background:#34394a;height:5px;border-radius:2px;}
QSlider::sub-page:horizontal {background:#b59bfd;border-radius:2px;}
QSlider::handle:horizontal {background:#ede6ff;width:14px;margin:-5px 0;border-radius:7px;}
QSlider::handle:horizontal:disabled {background:#555866;}
QProgressBar {background:#333644;border:0;border-radius:3px;max-height:6px;min-height:6px;}
QProgressBar::chunk {background:#6ce3cb;border-radius:3px;}
QPushButton#small {font-size:13px;padding:5px 9px;}
QPushButton#small:checked {background:#443862; border-color:#8972ca;}
QScrollArea, QScrollArea > QWidget > QWidget {background:transparent; border:0px;}
QScrollBar:vertical {background:#1b1e27;width:7px;border-radius:3px;}
QScrollBar::handle:vertical {background:#51576c;border-radius:3px;min-height:24px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0px;}
QScrollBar::add-page, QScrollBar::sub-page {background:none;}
QSpinBox, QListWidget {background:#222633; color:#fff; selection-background-color:#514582; padding:7px; border:1px solid #373b4a;border-radius:7px;}
QListWidget::item {padding:6px;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:14px; height:14px; border:1px solid #787e97; border-radius:4px; background:#292c3b;}
QCheckBox::indicator:checked {background:#b7a0ff; border:3px solid #584889;width:10px;height:10px;}
QFrame#segments {background:#1a1d27;border:1px solid #252939;border-radius:13px;}
QFrame#inspector, QFrame#footer {background:#1a1d26;border:1px solid #2b2f3d;border-radius:17px;}
QPushButton#nav {background:transparent;color:#b0b6c9;border:0;padding:8px 16px; border-radius:9px;}
QPushButton#nav:checked {background:#353046;color:#e3d9ff;}
QPushButton#tool {border:0;background:transparent;color:#adb3c5;padding:7px 10px;font-size:13px;}
QPushButton#tool:checked, QPushButton#tool:hover, QPushButton#link:hover, QPushButton#nav:hover {background:#272a38;color:#f4f5ff;}
QLineEdit {background:#1b1e28;border-color:#303443;font-weight:400;}
QPushButton#add {background:#322b49;border-color:#4a4067;color:#d3c4ff;}
QPushButton#add:hover {background:#433859;}
QPushButton#link {color:#c7b5ff; border:0;background:transparent;font-size:13px;padding:4px;}
QPushButton#preview, QPushButton#primary, QPushButton#check, QPushButton#stop, QPushButton#mute {padding:11px 16px;border-radius:11px;}
QPushButton#check {background:#262b38;border-color:#353b4c;}
QPushButton#check:hover {background:#303747;}
QPushButton#primary:disabled,QPushButton#check:disabled,QPushButton#add:disabled {color:#7e8496;background:#242734;}
QLabel#status {font-size:14px;font-weight:600;padding:0;}
QLabel#head {font-size:25px; font-weight:650;}
QPushButton:focus, QLineEdit:focus, QComboBox:focus {border-color:#9482d8;}
QToolTip {background:#262b36; color:#fafafa; border:1px solid #3c4151;}
"""


def label(text, kind=""):
    item = QLabel(text)
    item.setObjectName(kind)
    item.setTextFormat(Qt.TextFormat.PlainText)
    return item


def button(text, callback, kind=""):
    btn = QPushButton(text)
    btn.setObjectName(kind)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(callback)
    return btn


def card():
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(19, 16, 19, 16)
    layout.setSpacing(10)
    return frame, layout


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(10)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, int):
            layout.addSpacing(item)
        else:
            layout.addWidget(item)
    return layout


def icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#b5a1ff"))
    p.drawRoundedRect(0, 0, 64, 64, 17, 17)
    p.setPen(QPen(QColor("#171324"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for i, h in enumerate([6, 13, 20, 10, 5]):
        p.drawLine(14 + i * 9, 32 - h, 14 + i * 9, 32 + h)
    p.end()
    return QIcon(pix)


class Banner(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(106)
        self.levels = deque(maxlen=20)
        self.image = QPixmap()
        stack = QVBoxLayout(self)
        stack.setContentsMargins(16, 12, 16, 12)
        stack.setSpacing(1)
        self.tag = label("SELECTED VOICE", "section")
        self.name = label("Choose a voice", "head")
        self.info = label("Choose a voice on the left.", "sub")
        for w in (self.tag, self.name, self.info):
            stack.addWidget(w)

    def paintEvent(self, evt):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        fill = QLinearGradient(0, 0, w, 70)
        fill.setColorAt(0, QColor("#292442"))
        fill.setColorAt(0.6, QColor("#393057"))
        fill.setColorAt(1, QColor("#365075"))
        p.setBrush(fill)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(self.rect()), 15, 15)
        if not self.image.isNull():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(w - 104, 8, 90, 90, self.image)
        for i in range(20):
            f = i / 19
            color = QColor.fromRgbF(0.76 - 0.39 * f, 0.61 + 0.28 * f, 0.99 - 0.17 * f, 0.82)
            if self.levels:
                peak = self.levels[i] if i < len(self.levels) else 0
                h = 1 + int(21 * min(1, math.sqrt(peak)))
            else:
                h = 1 + int(math.sin(f * math.pi) * (10 + 6 * math.cos(i * 1.6) + 4 * math.sin(i)))
            x = w - (128 if self.image.isNull() else 181) + i * 4
            p.setPen(QPen(color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(x, 52 - h, x, 52 + h)
        p.end()


TUNING = (
    ("pitch", "Pitch", -12, 12, 0),
    ("brightness", "Brightness", -100, 100, 0),
    ("gate_db", "Noise gate", -90, -15, -60),
    ("gain", "Volume", 0, 200, 100),
    ("strength", "Index blend", 0, 100, 0),
    ("mix", "Effect mix", 0, 100, 100),
)
ROOT = Path(__file__).resolve().parents[1]


def page():
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(12)
    return w, v


def scroll(widget):
    area = QScrollArea()
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidgetResizable(True)
    area.setWidget(widget)
    return area


def clear_layout(layout):
    while layout.count():
        obj = layout.takeAt(0)
        if obj.widget():
            obj.widget().hide()
            obj.widget().deleteLater()


def tune_buffer(folder, strength, cancelled, progress):
    """Try progressively longer buffers with the current retrieval blend."""
    for duration in BLOCKS:
        if cancelled():
            raise InterruptedError("Cancelled.")
        progress(f"Testing {duration} ms on this PC…")
        engine = Runtime(folder, cancelled, ms=duration, strength=strength, benchmark_blocks=32)
        if assess_buffer(duration, engine.timings).stable or duration == BLOCKS[-1]:
            return engine
        engine.close()


@dataclass
class Selection:
    key: str
    runtime: object
    settings: dict


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"VoiceChanger  {__version__}")
        self.setWindowIcon(icon())
        self.resize(1120, 704)
        self.setMinimumSize(916, 615)
        self.setAcceptDrops(True)
        self.runtime = self.cached = self.live = self.pending = self.job = None
        self.key = self.idle = self.tray = self.hooks = None
        self.before = self.overlay = self.probe = None
        self.pending_settings = None
        self.diagnostics_tick = 0
        self.sending = self.calibrating = self.closing = False
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.messages = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.controls = {}
        self.settings = HOME / "preferences.json"
        HOME.mkdir(exist_ok=True, parents=True)
        try:
            self.pref = json.loads(self.settings.read_text("utf8"))
            if not isinstance(self.pref, dict):
                self.pref = {}
        except (OSError, ValueError):
            self.pref = {}
        self.keys = self.pref.get("keys", DEFAULT_KEYS.copy())
        self.snapshots = self.pref.setdefault("snapshots", {})
        self.failures = {}
        self.board = Board(HOME)
        self.block_ms = self.pref.get("block_ms", MS)
        if self.block_ms not in BLOCKS:
            self.block_ms = MS
        self.rescan_timer = QTimer(self)
        self.rescan_timer.setSingleShot(True)
        self.rescan_timer.timeout.connect(self.scan)
        self.build()
        self.scan()
        for combo in (self.mic, self.monitor):
            combo.currentIndexChanged.connect(self.device_changed)
        self.catalog()
        self.show_shortcuts()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)
        last = Path(self.pref.get("last", "")).name
        self.choose(last if last in self.names else next(iter(self.paths), "robot"))
        self.sync()

    def build(self):
        base, stack = page()
        base.setObjectName("base")
        self.setCentralWidget(base)
        stack.setContentsMargins(24, 18, 24, 18)
        stack.setSpacing(20)
        badge = label("")
        badge.setPixmap(icon().pixmap(32, 32))
        self.state = label("Idle", "status")
        self.pages = QStackedWidget()
        self.tabs = QButtonGroup(self)
        top = row(badge, label("VoiceChanger", "brand"), None)
        segmented = QFrame()
        segmented.setObjectName("segments")
        nav = QHBoxLayout(segmented)
        nav.setSpacing(2)
        nav.setContentsMargins(4, 4, 4, 4)
        top.addWidget(segmented)
        top.addStretch()
        for i, (name, shape) in enumerate(
            (
                ("Voices", "voice"),
                ("Soundboard", "board"),
                ("Shortcuts", "keyboard"),
                ("Settings", "settings"),
            )
        ):
            btn = button(
                name, lambda checked=False, i=i: self.navigate(i), "nav" if i < 2 else "tool"
            )
            btn.setIcon(symbol(shape))
            btn.setIconSize(QSize(18, 18))
            btn.setAccessibleName(name)
            btn.setToolTip(name)
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            self.tabs.addButton(btn, i)
            if i < 2:
                btn.setMinimumWidth(112)
                nav.addWidget(btn)
            else:
                top.addWidget(btn)
        stack.addLayout(top)
        self.pages.addWidget(self.voices_page())
        self.board_page = BoardPage(
            self.board, self.trigger, self.stop_clips, lambda i: self.bind(f"pad:{i}")
        )
        self.pages.addWidget(self.board_page)
        keypage, keys = page()
        keys.addWidget(label("GLOBAL SHORTCUTS", "section"))
        keys.addWidget(
            label("These keys also work in games. You can only start sending from the app.", "sub")
        )
        keybody = QWidget()
        self.listkeys = QGridLayout(keybody)
        self.listkeys.setSpacing(9)
        self.listkeys.setColumnStretch(0, 1)
        keys.addWidget(scroll(keybody), 1)
        self.pages.addWidget(keypage)
        self.pages.addWidget(self.settings_page())
        stack.addWidget(self.pages, 1)
        footer, bar = card()
        footer.setObjectName("footer")
        bar.setContentsMargins(16, 13, 16, 13)
        bar.setSpacing(7)
        self.current = label("Choose a voice", "number")
        self.status = label("", "sub")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setMinimumHeight(18)
        self.cancel_btn = button("Cancel", self.cancel.set, "small")
        self.cancel_btn.hide()
        self.clip_stop = button("Stop clips", self.stop_clips, "small")
        self.clip_stop.hide()
        self.hear = QCheckBox("Hear myself")
        self.hear.setChecked(self.pref.get("hear_self", False))
        self.hear.setToolTip("Also play my voice in headphones while sending.")
        self.hear.toggled.connect(self.monitor_change)
        self.preview = button("Preview", lambda: self.arm(False), "preview")
        self.preview.setIcon(symbol("headphones"))
        self.send = button("Send to Discord", lambda: self.arm(True), "primary")
        self.send.setIcon(symbol("send", "#171228"))
        self.mute = button("Mute mic", self.toggle_mute, "mute")
        self.mute.setToolTip("Mute only your voice. Clips can still play.")
        self.stop = button("Stop all", self.disarm, "stop")
        self.setup = button("Discord setup", lambda: self.navigate(3), "link")
        self.setup.setToolTip("Choose devices and check the virtual cable")
        self.stop.setToolTip("Stop microphone and soundboard (Esc)")
        for item in (self.preview, self.send, self.mute):
            item.setCheckable(True)
            item.setIconSize(QSize(18, 18))
        self.preview.setMinimumWidth(124)
        self.send.setMinimumWidth(178)
        left, col = page()
        col.setSpacing(3)
        col.addLayout(row(self.state, self.current, None))
        col.addWidget(self.status)
        line = row(
            left,
            self.setup,
            self.cancel_btn,
            self.clip_stop,
            self.hear,
            self.mute,
            self.preview,
            self.send,
            self.stop,
        )
        line.setStretch(0, 1)
        bar.addLayout(line)
        self.meter_strip, sub = page()
        self.meters = []
        bars = QHBoxLayout()
        bars.setSpacing(24)
        for text in ("Mic", "Output"):
            meter = QProgressBar()
            meter.setRange(0, 100)
            meter.setTextVisible(False)
            meter.setAccessibleName(text)
            self.meters.append(meter)
            bars.addLayout(row(label(text, "sub"), meter), 1)
        sub.addLayout(bars)
        bar.addWidget(self.meter_strip)
        stack.addWidget(footer)
        self.shortcut = QShortcut("Esc", self)
        self.shortcut.activated.connect(self.disarm)

    def navigate(self, i):
        self.pages.setCurrentIndex(i)
        self.tabs.button(i).setChecked(True)
        if i == 2:
            self.show_shortcuts()
        self.sync()

    def voices_page(self):
        pane = QWidget()
        split = QHBoxLayout(pane)
        split.setSpacing(20)
        split.setContentsMargins(0, 0, 0, 0)
        left, v = page()
        v.setSpacing(16)
        self.search = QLineEdit()
        self.search.addAction(symbol("search", "#939bb0"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setPlaceholderText("Search voices")
        self.search.setAccessibleName("Search voices")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(100)
        self.search.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.search.textChanged.connect(self.draw_tiles)
        self.filter = DeviceBox()
        self.filter.addItems(["All voices", "Favorites", "Recent", "AI voices", "Effects"])
        self.filter.setAccessibleName("Filter voices")
        self.filter.currentIndexChanged.connect(self.draw_tiles)
        self.add = button("Add voice", self.add_menu, "add")
        self.add.setIcon(symbol("plus", "#d6caff"))
        self.add.setToolTip("Import a model, browse Downloads, or get the English demo")
        self.import_menu = QMenu(self)
        self.import_menu.addAction("Import voice from file…", self.pick)
        self.inbox = self.import_menu.addAction("Find in Downloads…", self.find_downloads)
        self.import_menu.addSeparator()
        self.download = self.import_menu.addAction("Download English demo…", self.download_voice)
        tools = row(self.search, self.filter, self.add)
        tools.setStretch(0, 1)
        v.addLayout(tools)
        self.tile_body = QWidget()
        self.grid = QGridLayout(self.tile_body)
        self.grid.setContentsMargins(0, 0, 2, 0)
        self.grid.setSpacing(12)
        self.tile_area = scroll(self.tile_body)
        v.addWidget(self.tile_area, 1)
        split.addWidget(left, 1)
        right, rv = card()
        right.setObjectName("inspector")
        right.setMinimumWidth(312)
        right.setMaximumWidth(378)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        self.banner = Banner()
        for item in (self.banner.name, self.banner.info):
            item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rv.addWidget(self.banner)
        body, tv = page()
        tv.setContentsMargins(18, 10, 18, 14)
        tv.setSpacing(9)
        self.fine = button("Fine-tune", self.show_tuning, "link")
        self.fine.setCheckable(True)
        self.fine.setIcon(symbol("sliders", "#cabaff"))
        self.reset = button("Reset", self.reset_voice, "link")
        self.manage = button("•••", lambda: self.menu(self.key), "link")
        self.manage.setAccessibleName("Voice options")
        self.manage.setToolTip("Artwork, favorite, shortcuts and voice options")
        self.extra = button("Edit effect", self.edit_effect, "small")
        self.snap = button("Snapshots", self.snapshot_menu, "link")
        self.snap.setToolTip("Save this tuning or recall a named voice snapshot")
        tv.addLayout(row(self.fine, None, self.snap, self.reset, self.manage))
        self.groups = {}
        self.dials, self.dial_layout = page()
        self.dial_layout.setSpacing(10)
        hints = {
            "pitch": "Shift your voice up or down in semitones.",
            "brightness": "Make the voice darker or brighter.",
            "gate_db": "Mute background noise below this level. Move fully left to turn it off.",
            "gain": "Set the volume of your voice independently of clips.",
            "strength": "Blend the model’s retrieval index into the voice.",
            "mix": "Lower for more of your natural voice. At 0% the effect is off.",
        }
        for key, name, low, hi, value in TUNING:
            txt = label("", "number")
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(low, hi)
            slider.setValue(value)
            slider.setAccessibleName(name)
            slider.setToolTip(hints[key])
            self.controls[key] = (slider, txt)
            group, gv = page()
            gv.setSpacing(3)
            gv.addStretch()
            gv.addLayout(row(label(name), None, txt))
            gv.addWidget(slider)
            gv.addStretch()
            slider.valueChanged.connect(self.adjust)
            slider.sliderReleased.connect(self.save)
            self.dial_layout.addWidget(group, 1)
            self.groups[key] = group
        tv.addWidget(self.dials, 1)
        tv.addWidget(self.extra)
        self.check = button("Mic check", self.checkup, "check")
        self.check.setIcon(symbol("mic"))
        self.check.setToolTip(
            "Record four seconds and compare your original and changed voice privately"
        )
        self.changes, change_box = page()
        self.apply_voice = button("Apply", self.apply_draft, "add")
        self.revert = button("Cancel", self.cancel_draft, "small")
        change_box.addLayout(row(self.revert, self.apply_voice))
        self.changes.hide()
        tv.addWidget(self.changes)
        tv.addWidget(self.check)
        rv.addWidget(body, 1)
        split.addWidget(right)
        self.show_tuning()
        self.adjust()
        return pane

    def add_menu(self):
        self.import_menu.popup(self.add.mapToGlobal(self.add.rect().bottomLeft()))

    def show_tuning(self):
        advanced = self.fine.isChecked()
        self.fine.setText("Back to basics" if advanced else "Fine-tune")
        self.fine.setIcon(symbol("back" if advanced else "sliders", "#cabaff"))
        self.reset.setVisible(advanced)
        self.snap.setVisible(not advanced)
        ai = self.key in getattr(self, "paths", {})
        visible = {"pitch", "gain"}
        if advanced:
            visible = {"brightness", "gate_db"}
            if not ai and self.key != "natural":
                visible.add("mix")
            if ai and self.controls["strength"][0].isEnabled():
                visible.add("strength")
        for key, widget in self.groups.items():
            widget.setVisible(key in visible)
        self.extra.setVisible(
            self.key == "custom"
            or (advanced and self.key in ("radio", "robot", "echo", "demonic", "megaphone"))
        )
        self.extra.setText("Edit chain" if self.key == "custom" else "Edit effect")

    def settings_page(self):
        pane, layout = page()
        route, rv = card()
        self.refresh = button("Rescan", self.scan, "small")
        self.link = label("", "number")
        self.driver = button("Finish audio setup", self.setup_driver, "small")
        rv.addLayout(
            row(
                label("1    CHOOSE YOUR DEVICES", "section"),
                None,
                self.link,
                self.driver,
                self.refresh,
            )
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(9)
        self.mic = DeviceBox()
        self.monitor = DeviceBox()
        for i, (combo, name) in enumerate(((self.mic, "Microphone"), (self.monitor, "Headphones"))):
            combo.setAccessibleName(name)
            combo.setMinimumContentsLength(10)
            combo.setSizeAdjustPolicy(
                DeviceBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            grid.addWidget(label(name, "sub"), i, 0)
            grid.addWidget(combo, i, 1)
        rv.addLayout(grid)
        self.private_check = button("Mic check", self.checkup, "small")
        rv.addLayout(
            row(
                label("Keep Windows playback on headphones. Try your mic privately.", "sub"),
                None,
                self.private_check,
            )
        )
        layout.addWidget(route)
        discord, dv = card()
        self.cable_check = button("Test cable with Spring", self.test_cable, "small")
        dv.addLayout(row(label("2    CONNECT DISCORD", "section"), None, self.cable_check))
        self.hint = label("", "sub")
        self.hint.setWordWrap(True)
        dv.addWidget(self.hint)
        self.probe_status = label("", "number")
        self.probe_status.setWordWrap(True)
        self.probe_status.hide()
        dv.addWidget(self.probe_status)
        instructions = label(
            "Leave calls before testing. The test sends the Spring clip to the cable with your microphone off. "
            "Then use Send to Discord and Discord’s Mic Test with Hear myself off.",
            "sub",
        )
        instructions.setWordWrap(True)
        dv.addWidget(instructions)
        layout.addWidget(discord)
        performance, pv = card()
        pv.addWidget(label("PERFORMANCE", "section"))
        self.buffer = DeviceBox()
        self.optimize = button("Auto-tune", self.tune, "small")
        self.optimize.setToolTip(
            "With an AI voice selected, test buffer sizes using the current index blend. Mic stays off."
        )
        self.buffer.setAccessibleName("AI buffer")
        for ms in BLOCKS:
            self.buffer.addItem(f"{ms} ms", ms)
        self.buffer.setCurrentIndex(BLOCKS.index(self.block_ms))
        self.buffer.activated.connect(self.change_buffer)
        pv.addLayout(
            row(
                label("AI buffer", "sub"),
                self.buffer,
                self.optimize,
                label("Run Auto-tune with your game open.", "sub"),
                None,
            )
        )
        self.diagnostics = label("", "sub")
        self.diagnostics.setWordWrap(True)
        pv.addWidget(self.diagnostics)
        layout.addWidget(performance)
        settings, sv = card()
        sv.addWidget(label("DESKTOP", "section"))
        self.startup = QCheckBox("Start in the system tray when I sign in to Windows")
        self.startup.setEnabled(False)
        self.minimize = QCheckBox("Hide in the system tray when minimized")
        self.watch = QCheckBox("Look for new RVC ZIP and PTH files in Downloads")
        self.minimize.setChecked(bool(self.pref.get("minimize")))
        self.watch.setChecked(bool(self.pref.get("watch")))
        self.overlay_enabled = QCheckBox("Show game overlay when audio is active")
        self.overlay_enabled.setToolTip("Click-through status for windowed and borderless games")
        self.overlay_enabled.setChecked(bool(self.pref.get("overlay")))
        self.corner = DeviceBox()
        self.corner.setAccessibleName("Overlay position")
        self.corner.addItems(["Top right", "Top left", "Bottom right", "Bottom left"])
        self.corner.setCurrentText(self.pref.get("corner", "Top right"))
        self.corner.setEnabled(self.overlay_enabled.isChecked())
        self.overlay_enabled.toggled.connect(self.corner.setEnabled)
        self.overlay_enabled.toggled.connect(self.save)
        self.corner.currentIndexChanged.connect(self.save)
        sv.addLayout(row(self.overlay_enabled, None, self.corner))
        for item in (self.startup, self.minimize, self.watch):
            sv.addWidget(item)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.update_downloads)
        self.watch.toggled.connect(self.set_watcher)
        self.minimize.toggled.connect(self.save)
        self.set_watcher()
        layout.addWidget(settings)
        info = label(
            'VB-CABLE is donationware by <a style="color:#bba8ff" href="https://vb-audio.com/Cable/">VB-Audio</a>.   <a style="color:#bba8ff" href="https://vb-audio.com/Services/licensing.htm">Licensing</a>   ·   <a style="color:#bba8ff" href="https://shop.vb-audio.com/en/win-apps/11-vb-cable.html">Support VB-Audio</a>',
            "sub",
        )
        info.setTextFormat(Qt.TextFormat.RichText)
        info.setOpenExternalLinks(True)
        layout.addWidget(info)
        layout.addStretch()
        return scroll(pane)

    def catalog(self):
        self.paths = {}
        self.names = {}
        for path in voices():
            try:
                data = metadata(path)
                if not isinstance(data["name"], str) or not isinstance(data["rate"], int):
                    continue
                self.names[path.name] = data["name"]
                self.paths[path.name] = path
            except (OSError, KeyError, ValueError, TypeError):
                continue
        self.names.update(EFFECTS)
        self.draw_tiles()

    def art(self, key):
        return HOME / "artwork" / (key + ".png")

    def draw_tiles(self, *args):
        if not hasattr(self, "names"):
            return
        clear_layout(self.grid)
        self.tiles = {}
        filt = self.filter.currentIndex()
        fav = self.pref.get("favorites", [])
        items = list(self.names)
        if filt == 1:
            items = [k for k in items if k in fav]
        if filt == 2:
            items = [k for k in self.pref.get("recent", []) if k in self.names]
        if filt == 3:
            items = list(self.paths)
        if filt == 4:
            items = list(EFFECTS)
        query = self.search.text().lower().strip()
        items = [k for k in items if query in self.names[k].lower()]
        columns = 4
        rows = (len(items) + columns - 1) // columns
        self.tile_body.setMinimumHeight(max(0, rows * 112 - 12))
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        for i, k in enumerate(items):
            tile = VoiceTile(
                k,
                self.names[k],
                self.keys.get("voice:" + k, ""),
                k == self.key,
                k in fav,
                self.art(k),
            )
            tile.clicked.connect(lambda checked=False, key=k: self.choose(key))
            tile.favorite.connect(lambda key=k: self.favorite(key))
            tile.customContextMenuRequested.connect(
                lambda pos, key=k, b=tile: self.menu(key, b.mapToGlobal(pos))
            )
            self.grid.addWidget(tile, i // columns, i % columns)
            self.tiles[k] = tile
        for col in range(columns):
            self.grid.setColumnStretch(col, 1)
        if not items:
            msg = label(
                [
                    "No voices match your search.",
                    "Select the star on a voice to save it here.",
                    "Recently used voices appear here.",
                    "Import a local model or download a voice.",
                    "No effects match your search.",
                ][filt],
                "sub",
            )
            msg.setWordWrap(True)
            self.grid.addWidget(msg, 0, 0, 1, columns)

    def favorite(self, key):
        favorites = self.pref.setdefault("favorites", [])
        if key in favorites:
            favorites.remove(key)
        else:
            favorites.append(key)
        self.save()
        self.draw_tiles()

    def new_snapshot(self):
        if not self.runtime:
            return
        title, ok = QInputDialog.getText(
            self,
            "Save snapshot",
            "Name this version of " + self.names[self.key],
            text=self.names[self.key]
            + " "
            + str(1 + sum(item["key"] == self.key for item in self.snapshots.values())),
        )
        if ok and title.strip():
            ident = uuid4().hex
            self.snapshots[ident] = dict(
                name=title.strip()[:48], key=self.key, settings=self.tuning()
            )
            self.save()
            self.show_shortcuts()
            self.snapshot_menu()

    def remove_snapshot(self, ident):
        self.snapshots.pop(ident, None)
        key = "snapshot:" + ident
        if self.hooks:
            self.hooks.register(key, "")
        self.keys.pop(key, None)
        self.failures.pop(key, None)
        self.save()
        self.show_shortcuts()

    def snapshot_menu(self):
        menu = QMenu(self)
        menu.addAction("Save current tuning…", self.new_snapshot)
        for ident, item in self.snapshots.items():
            if item["key"] not in self.names:
                continue
            action = "snapshot:" + ident
            text = item["name"] + "   ·   " + self.names[item["key"]]
            sub = menu.addMenu(text.replace("&", "&&"))
            sub.addAction(
                "Load snapshot",
                lambda checked=False, s=item: self.choose(s["key"], settings=s["settings"]),
            )
            sub.addAction(
                self.keys.get(action, "Assign shortcut…"),
                lambda checked=False, a=action: self.bind(a),
            )
            sub.addSeparator()
            sub.addAction(
                "Remove snapshot", lambda checked=False, i=ident: self.confirm_remove_snapshot(i)
            )
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.snap.mapToGlobal(self.snap.rect().bottomLeft()))

    def confirm_remove_snapshot(self, ident):
        if (
            QMessageBox.question(
                self, "Remove snapshot", "Remove this saved tuning and its shortcut?"
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.remove_snapshot(ident)

    def menu(self, key, pos=None):
        if not key or self.pending or self.calibrating:
            return
        menu = QMenu(self)
        if key == self.key:
            menu.addAction("Save snapshot…", self.new_snapshot)
        menu.addAction("Change shortcut…", lambda: self.bind("voice:" + key))
        menu.addAction(
            "Remove favorite" if key in self.pref.get("favorites", []) else "Add favorite",
            lambda: self.favorite(key),
        )
        art = menu.addAction("Choose artwork…")
        clear = menu.addAction("Clear artwork")
        clear.setEnabled(self.art(key).exists())
        path = self.paths.get(key)
        if path:
            menu.addSeparator()
            rename = menu.addAction("Rename voice…")
            attach = menu.addAction("Attach index as new voice…")
            remove = menu.addAction("Remove local copy…")
            for action in (remove, attach):
                action.setEnabled(not self.live and not self.before)
        chosen = menu.exec(pos or self.manage.mapToGlobal(self.manage.rect().bottomLeft()))
        menu.deleteLater()
        if not chosen:
            return
        try:
            if chosen == art:
                file, _ = QFileDialog.getOpenFileName(
                    self, "Choose a square image", "", "Image (*.png *.jpg *.jpeg *.webp *.bmp)"
                )
                if not file:
                    return
                pix = QPixmap(file)
                if pix.isNull():
                    raise ValueError("This image could not be read.")
                img = pix.scaled(
                    180,
                    180,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.art(key).parent.mkdir(parents=True, exist_ok=True)
                if not img.copy((img.width() - 180) // 2, (img.height() - 180) // 2, 180, 180).save(
                    str(self.art(key))
                ):
                    raise OSError("Cannot save image.")
            elif chosen == clear:
                self.art(key).unlink(missing_ok=True)
            elif path and chosen == rename:
                data = metadata(path)
                name, ok = QInputDialog.getText(self, "Rename", "Voice name", text=data["name"])
                if ok and name.strip():
                    data["name"] = name.strip()[:64]
                    write_json(path / "result.json", data)
            elif path and chosen == attach:
                file, _ = QFileDialog.getOpenFileName(
                    self, "Attach index", "", "RVC index (*.zip *.index)"
                )
                if file:
                    self.import_file(dict(source=file, attach=path))
            elif path and chosen == remove and not self.live:
                if (
                    QMessageBox.question(
                        self,
                        "Remove voice",
                        "Delete this app's copy and its cache? The source file will stay in place.",
                    )
                    != QMessageBox.StandardButton.Yes
                ):
                    return
                if self.key == key:
                    self.choose("robot")
                if self.cached and self.cached.folder == path:
                    self.cached.close()
                    self.cached = None
                if (
                    path.parent.resolve() != (HOME / "voices").resolve()
                    or path.is_symlink()
                    or path.is_junction()
                ):
                    raise ValueError("Cannot remove this folder.")
                shutil.rmtree(path)
                self.art(key).unlink(missing_ok=True)
                self.pref.pop(key, None)
                for ident, item in list(self.snapshots.items()):
                    if item["key"] == key:
                        self.remove_snapshot(ident)
                for group in ("favorites", "recent"):
                    self.pref[group] = [i for i in self.pref.get(group, []) if i != key]
                self.keys.pop("voice:" + key, None)
                if self.hooks:
                    self.hooks.register("voice:" + key, "")
                self.save()
            self.catalog()
            self.describe()
        except (OSError, ValueError) as e:
            self.status.setText(str(e)[:190])

    def candidates(self):
        root = Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        try:
            found = [
                p
                for p in root.iterdir()
                if p.suffix.lower() in (".zip", ".pth")
                and p.is_file()
                and not p.is_symlink()
                and 1_000_000 < p.stat().st_size <= 2 * 1024**3
            ]
            return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:60]
        except OSError:
            return []

    def set_watcher(self, *args):
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        if self.watch.isChecked():
            self.watcher.addPath(
                QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
            )
        self.update_downloads()
        if args:
            self.save()

    def update_downloads(self, *args):
        count = len(self.candidates()) if self.watch.isChecked() else 0
        self.inbox.setText(f"Find in Downloads ({count})…" if count else "Find in Downloads…")

    def find_downloads(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Review Downloads")
        dlg.resize(560, 375)
        col = QVBoxLayout(dlg)
        msg = label("Recent ZIP and PTH files. Only choose trusted RVC models you can use.", "sub")
        msg.setWordWrap(True)
        col.addWidget(msg)
        listing = QListWidget()
        col.addWidget(listing)
        for path in self.candidates():
            item = QListWidgetItem(path.name)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            listing.addItem(item)
        if not listing.count():
            msg.setText("No recent ZIP or PTH files in Downloads. Use Import voice to browse.")
        review = button("Review model", dlg.accept)
        review.setEnabled(False)
        listing.currentItemChanged.connect(lambda: review.setEnabled(bool(listing.currentItem())))
        listing.itemDoubleClicked.connect(dlg.accept)
        col.addLayout(row(None, button("Cancel", dlg.reject), review))
        if dlg.exec() and listing.currentItem():
            path = Path(listing.currentItem().data(Qt.ItemDataRole.UserRole))
            self.review([path])

    def download_voice(self):
        from . import catalog

        if not self.pending and catalog.confirm(self):
            self.launch(
                "download",
                lambda: catalog.fetch(self.messages.put, self.cancel.is_set),
                "Downloading voice…",
            )

    def setup_driver(self):
        import ctypes

        maintenance = ROOT / "Maintenance.exe"
        vendor = ROOT / "work" / "VB-CABLE" / "VBCABLE_Setup_x64.exe"
        try:
            if maintenance.exists():
                subprocess.Popen([str(maintenance), "/driver"])
            elif (
                vendor.exists()
                and hashlib.sha256(vendor.read_bytes()).hexdigest()
                == "734c35dfa6d98f48782a451633ceb471166ec70d60482fd89a1123d0ee3c4f41"
            ):
                if (
                    ctypes.windll.shell32.ShellExecuteW(
                        None, "runas", str(vendor), None, str(vendor.parent), 1
                    )
                    <= 32
                ):
                    self.status.setText("Driver setup cancelled.")
            else:
                self.status.setText("Run VoiceChanger Setup again to finish installing VB-CABLE.")
        except OSError as e:
            self.status.setText(str(e))

    def edit_effect(self):
        key = self.key
        if key not in EFFECTS:
            return
        params = self.runtime.params
        dlg = QDialog(self)
        dlg.setWindowTitle(self.names[key] + " settings")
        dlg.setMinimumWidth(390)
        v = QVBoxLayout(dlg)
        stages = []
        if key == "custom":
            v.addWidget(label("Effects run from top to bottom.", "sub"))
            for i in range(4):
                sel = DeviceBox()
                sel.addItem("Off", None)
                for k, name in EFFECTS.items():
                    if k not in ("natural", "custom"):
                        sel.addItem(name, k)
                if i < len(params["chain"]):
                    sel.setCurrentIndex(sel.findData(params["chain"][i]))
                v.addLayout(row(label(f"Stage {i + 1}"), None, sel))
                stages.append(sel)
        boxes = {}
        for field, name, lo, hi, scale, kinds in (
            ("drive", "Drive (%)", 0, 100, 100, ("radio", "demonic", "megaphone", "robot")),
            ("robot_hz", "Modulation (Hz)", 20, 150, 1, ("robot",)),
            ("delay_ms", "Delay (ms)", 40, 600, 1, ("echo",)),
            ("feedback", "Echo feedback (%)", 0, 75, 100, ("echo",)),
        ):
            if key != "custom" and key not in kinds:
                continue
            box = QSpinBox()
            box.setRange(lo, hi)
            box.setValue(round(params[field] * scale))
            boxes[field] = (box, scale)
            v.addLayout(row(label(name), None, box))
        v.addLayout(row(None, button("Cancel", dlg.reject), button("Apply", dlg.accept, "primary")))
        if dlg.exec():
            self.stage_tuning()
            changed = {k: box.value() / s for k, (box, s) in boxes.items()}
            if stages:
                changed["chain"] = [s.currentData() for s in stages if s.currentData()] or [
                    "natural"
                ]
            self.runtime.set_params(changed)
            self.set_values(self.values())
            self.save()

    def describe(self):
        if self.key not in self.names:
            return
        name = self.names[self.key]
        self.banner.image = artwork(self.key, self.art(self.key))
        self.banner.update()
        self.banner.name.setText(
            self.banner.name.fontMetrics().elidedText(
                name,
                Qt.TextElideMode.ElideRight,
                max(103, self.banner.width() - (150 if self.banner.image.isNull() else 191)),
            )
        )
        self.banner.name.setToolTip(name)
        ai = self.key in self.paths
        self.banner.tag.setText("DRAFT" if self.before else "AI VOICE" if ai else "BUILT-IN VOICE")
        if ai:
            data = metadata(self.paths[self.key])
            self.banner.info.setText("Runs on this PC")
            self.banner.setToolTip(f"RVC v2    ·    {data['rate'] // 1000} kHz    ·    DirectML")
            self.controls["strength"][0].setEnabled(bool(data.get("index")))
            self.groups["strength"].setToolTip(
                "Retrieval index available" if data.get("index") else "No retrieval index attached"
            )
        else:
            self.banner.info.setText(
                {
                    "natural": "Your own voice",
                    "robot": "Metallic buzz",
                    "radio": "Lo-fi broadcast",
                    "high": "Light and bright",
                    "deep": "Lower and warmer",
                    "demonic": "Dark and distorted",
                    "helium": "Extra high pitch",
                    "echo": "Repeating delay",
                    "megaphone": "Loudspeaker effect",
                    "custom": "Combine up to 4 effects",
                }.get(self.key, "Live effect")
            )
            self.banner.setToolTip("Processes 10 ms at a time")
        self.voice_detail = self.banner.info.text()
        self.show_tuning()
        self.show_bypass()

    def change_buffer(self):
        if self.live or self.pending:
            return
        if self.key in self.paths:
            self.choose(self.key)
        else:
            self.block_ms = self.buffer.currentData()
            self.save()

    def tune(self):
        if self.pending or self.live or self.key not in self.paths or not self.runtime:
            return
        folder = self.paths[self.key]
        strength = self.values()["strength"] / 100
        self.save()
        self.launch(
            "tune",
            lambda: tune_buffer(folder, strength, self.cancel.is_set, self.messages.put),
            "Testing AI buffer sizes…",
        )

    def reset_voice(self):
        self.stage_tuning()
        if self.key in EFFECTS:
            self.runtime.set_params(EffectRuntime(self.key).params)
        self.set_values({})
        self.save()

    def set_values(self, values, *, switching=False):
        for k, name, lo, hi, default in TUNING:
            slider = self.controls[k][0]
            slider.blockSignals(True)
            if k == "pitch":
                lo, hi, self.base_pitch = pitch_range(self.key, self.effect_params())
                slider.setRange(lo, hi)
            slider.setValue(values.get(k, default))
            slider.blockSignals(False)
        self.adjust(switching=switching)

    def values(self):
        return {k: s.value() for k, (s, t) in self.controls.items()}

    def effect_params(self):
        return self.runtime.params if self.key in EFFECTS and self.runtime else None

    def tuning(self):
        data = self.values()
        if self.key in EFFECTS:
            data["params"] = self.runtime.params.copy()
        return data

    def show_bypass(self):
        if not self.runtime:
            return
        natural = passes_natural(self.key, self.values()["pitch"], self.effect_params())
        self.banner.info.setStyleSheet("color:#ffd28e;" if natural else "")
        self.banner.info.setText(
            "Natural voice passes through" if natural else getattr(self, "voice_detail", "")
        )

    def stream_settings(self):
        return {
            k: n if k in ("gate_db", "pitch") else n / 100.0
            for k, n in self.values().items()
            if k != "mix"
        }

    def adjust(self, *args, switching=False):
        if args:
            self.stage_tuning()
        for k, (slider, txt) in self.controls.items():
            n = slider.value()
            base = getattr(self, "base_pitch", 0)
            txt.setText(
                (
                    f"{n:+}  ·  {base + n:+} st total"
                    if base and n
                    else f"{base:+} st preset"
                    if base
                    else f"{n:+} semitones"
                    if n
                    else "Original"
                )
                if k == "pitch"
                else (f"{n} dB" if n > -90 else "Off")
                if k == "gate_db"
                else f"{n}%"
            )
        if self.runtime and self.key in EFFECTS:
            self.runtime.set_params({"mix": self.controls["mix"][0].value() / 100})
        if self.live and not switching and not (self.before and self.sending):
            for k, value in self.stream_settings().items():
                setattr(self.live, k, value)
        self.show_bypass()

    def save(self, *args):
        if self.runtime and not self.before:
            self.pref[self.key] = self.tuning()
            self.pref["last"] = str(self.paths.get(self.key, self.key))
            self.pref["block_ms"] = self.block_ms
        if self.mic.currentText():
            self.pref["mic"] = self.mic.currentText()
        if self.monitor.currentText():
            self.pref["monitor"] = self.monitor.currentText()
        self.pref.update(
            keys=self.keys,
            hear_self=self.hear.isChecked(),
            minimize=self.minimize.isChecked(),
            watch=self.watch.isChecked(),
            overlay=self.overlay_enabled.isChecked(),
            corner=self.corner.currentText(),
        )
        try:
            write_json(self.settings, self.pref)
        except OSError as e:
            self.status.setText(f"Settings could not be saved. {e}")

    def checkup(self):
        if self.live or self.pending or self.before or self.probe or not self.runtime:
            return
        from .checkup import Checkup

        self.stop_clips()
        self.calibrating = True
        dlg = None
        selection = None

        def load_voice(key, cancelled):
            if key in EFFECTS:
                return EffectRuntime(key, self.pref.get(key, {}).get("params"))
            return Runtime(self.paths[key], cancelled, ms=self.block_ms)

        try:
            dlg = Checkup(
                self,
                self.mic.currentData(),
                self.monitor.currentData(),
                self.runtime,
                self.tuning(),
                key=self.key,
                voices=self.names,
                preferences=self.pref,
                load_voice=load_voice,
                board_page=self.board_page,
            )
            self.comparison = dlg
            if dlg.exec():
                key = dlg.selected_key
                prior = self.tuning() if key == self.key else self.pref.get(key, {})
                selection = (key, {**prior, **dlg.recommendation})
        finally:
            self.calibrating = False
            self.comparison = None
            if dlg:
                dlg.deleteLater()
            self.sync()
        if selection:
            self.choose(selection[0], settings=selection[1])

    def device_changed(self, *args):
        if self.idle:
            self.stop_clips()
        self.save()
        if not self.routed_to_cable:
            self.hint.setText(
                self.discord_route
                + (self.monitor.currentText() or "your physical headphones")
                + "."
            )
        self.sync()
        if not self.pending and self.runtime:
            self.status.setText(self.ready_message())

    def ready_message(self):
        if self.mic.currentData() is None:
            return "Choose a microphone in Settings."
        if self.monitor.currentData() is None:
            return "Choose headphones in Settings."
        if len(self.cable) != 2:
            return "Set up VB-CABLE in Settings to send."
        return "Your microphone is off."

    def scan(self):
        import sounddevice as sd

        if self.live or self.calibrating or self.closing or self.probe:
            return
        self.stop_clips()
        for box in (self.mic, self.monitor):
            box.blockSignals(True)
        try:
            sd._terminate()
            sd._initialize()
            inputs, outputs, self.cable = devices()
        except Exception as e:
            inputs, outputs, self.cable = {}, {}, {}
            self.status.setText(str(e))
        for box, choices, key in ((self.mic, inputs, "mic"), (self.monitor, outputs, "monitor")):
            old = box.currentText() or self.pref.get(key)
            box.clear()
            for name, idx in choices.items():
                box.addItem(name, idx)
            if old and old in choices:
                box.setCurrentText(old)
            elif old:
                box.setCurrentIndex(-1)
            elif box.count():
                box.setCurrentIndex(
                    next(
                        (
                            i
                            for i, n in enumerate(choices)
                            if "head" in n.lower() or "corsair" in n.lower()
                        ),
                        0,
                    )
                )
        self.link.setText("VB-CABLE connected" if len(self.cable) == 2 else "VB-CABLE missing")

        for box in (self.mic, self.monitor):
            box.blockSignals(False)
        self.driver.setVisible(len(self.cable) != 2)
        try:
            default = sd.query_devices(kind="output")["name"].lower()
            routed_to_cable = isinstance(default, str) and "cable input" in default
        except Exception:
            routed_to_cable = False
        self.routed_to_cable = routed_to_cable
        warning = "Windows playback is set to the cable. Switch to headphones to avoid sending desktop sound. "
        listening = self.monitor.currentText() or "your physical headphones"
        self.discord_route = (
            "In Voice & Video, set Input to CABLE Output (VB-Audio Virtual Cable) and Output to "
        )
        self.hint.setText(
            (warning if routed_to_cable else "") + self.discord_route + listening + "."
        )
        self.probe_status.hide()
        self.hint.setStyleSheet("color:#ffb780;" if routed_to_cable else "")
        self.tabs.button(3).setText("Settings  !" if routed_to_cable else "Settings")
        self.sync()
        if self.runtime and not self.pending:
            self.status.setText(self.ready_message())

    def sync(self):
        busy = self.pending is not None
        active = self.live is not None
        testing = self.probe is not None
        ready = bool(
            self.runtime and self.mic.currentData() is not None and not busy and not testing
        )
        draft = self.before is not None
        self.setup.setVisible(not (active or busy or testing or self.pages.currentIndex() == 3))
        self.changes.setVisible(draft)
        self.apply_voice.setText("Apply live" if active and self.sending else "Apply voice")
        self.apply_voice.setEnabled(not busy)
        self.revert.setEnabled(not busy)
        self.check.setVisible(not draft)
        self.check.setEnabled(
            ready and self.monitor.currentData() is not None and not active and not draft
        )
        self.private_check.setEnabled(self.check.isEnabled())
        self.cable_check.setEnabled(
            testing
            or (not active and not busy and len(self.cable) == 2 and not self.routed_to_cable)
        )
        self.cable_check.setText("Stop cable test" if testing else "Test cable with Spring")
        self.dials.setEnabled(not busy)
        self.preview.setEnabled(
            (ready and self.monitor.currentData() is not None) or (active and not self.sending)
        )
        self.send.setEnabled(
            (ready and len(self.cable) == 2 and not draft) or (active and self.sending)
        )
        self.mute.setEnabled(active)
        self.stop.setEnabled(active or testing or bool(self.board.active))
        self._pad_state = (bool(self.board.active), bool(self.board.active_for("send")))
        self.buffer.setEnabled(not active and not busy and not testing and not draft)
        self.optimize.setEnabled(
            self.buffer.isEnabled()
            and bool(self.runtime)
            and self.key in getattr(self, "paths", {})
        )
        for widget in (self.manage, self.reset, self.extra, self.snap):
            widget.setEnabled(bool(self.runtime) and not busy)
        for widget in (self.add, self.inbox, self.download):
            widget.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        for item in (self.mic, self.monitor, self.refresh, self.driver):
            item.setEnabled(not active and not testing)
        self.preview.setChecked(active and not self.sending)
        self.send.setChecked(active and self.sending)
        self.preview.setText("Stop preview" if self.preview.isChecked() else "Preview")
        self.send.setText("Stop sending" if self.send.isChecked() else "Send to Discord")
        text, color = ("Ready" if self.runtime else "Idle", "#bdbfcf")
        if busy:
            text, color = "Preparing", "#c4afff"
        if testing:
            text, color = "Cable test", "#ffd28e"
        if active:
            text, color = ("Sending", "#6ce3cb") if self.sending else ("Private preview", "#d2bcff")
            if self.live.muted:
                text, color = "Muted", "#ff9aa8"
                if self.sending and self.board.active_for("send"):
                    text = "Clips live"
        self.state.setText(text)
        self.state.setStyleSheet(f"color:{color};")
        self.state.setToolTip("Press Esc in this window to stop everything.")
        current = self.active_name()
        self.current.setText(
            self.current.fontMetrics().elidedText(
                "·   " + current, Qt.TextElideMode.ElideRight, 120
            )
        )
        self.current.setToolTip(current)
        self.current.setVisible(self.pages.currentIndex() != 0 or (active and self.sending))
        self.meter_strip.setVisible(active)
        self.mute.setVisible(active)
        self.hear.setVisible(active and self.sending)
        self.stop.setVisible(
            testing or (bool(self.board.active) and not active and self.pages.currentIndex() != 1)
        )
        self.clip_stop.setVisible(
            bool(self.board.active) and active and self.pages.currentIndex() != 1
        )
        self.fine.setEnabled(bool(self.runtime))
        self.status.setVisible(not active or busy or bool(self.live.muted))
        if not active:
            if self.runtime and self.key in getattr(self, "paths", {}):
                timings = self.runtime.timings
                report = assess_buffer(self.block_ms, timings)
                self.diagnostics.setText(
                    f"Processing p95  {report.p95:.1f} ms / {self.block_ms} ms   ·   {len(timings)} blocks. "
                    + report.recommendation
                    + " Device and network delay excluded."
                )
            else:
                self.diagnostics.setText(
                    "Choose an AI voice to enable Auto-tune. Built-in effects use 10 ms blocks."
                )
        self.preview.setToolTip(
            "Stop sending and audition privately in headphones. Send again when ready."
            if active and self.sending
            else "Only play in physical headphones. Check Settings if unavailable."
        )
        self.send.setToolTip(
            "Send the mix through CABLE Input. Discord should listen to CABLE Output."
            if len(self.cable) == 2
            else "Finish VB-CABLE setup in Settings."
        )
        if self.tray:
            self.tray.setToolTip(f"VoiceChanger  ·  {text}  ·  {current}")
        self.refresh_overlay()

    def launch(self, kind, fn, message):
        self.cancel.clear()
        self.job = kind
        self.status.setText(message)
        self.pending = self.pool.submit(fn)
        self.sync()

    def active_name(self):
        key = self.key
        params = self.effect_params()
        pitch = self.controls["pitch"][0].value()
        if self.before and self.live and self.sending:
            key = self.before.key
            params = self.before.settings.get("params")
            pitch = self.before.settings.get("pitch", 0)
        name = getattr(self, "names", {}).get(key, "")
        if key != "natural" and passes_natural(key, pitch, params):
            return "Natural · " + name
        return name

    def refresh_overlay(self):
        pads = sorted(self.board.active)
        if self.closing or not self.overlay_enabled.isChecked() or not (self.live or pads):
            if self.overlay:
                self.overlay.hide()
            return
        if self.overlay is None:
            self.overlay = GameOverlay()
        muted = bool(self.live and self.live.muted)
        route = (
            "Sending"
            if self.live and self.sending
            else "Private preview"
            if self.live
            else "Headphones"
        )
        if muted:
            route += "   ·   Mic muted"
        elif self.live:
            route += "   ·   Mic on"
        sent = self.board.active_for("send")
        # A private pad preview may be playing while the mic is live.
        clips = "\n".join(
            ("Live" if i in sent else "Private") + f"   ·   {self.board.pads[i].name}"
            for i in pads
        )
        self.overlay.display(
            self.screen(), self.corner.currentText(), route, self.active_name(), clips, muted
        )

    def stage_tuning(self):
        # Both the settings and the runtime must stay unchanged on the send
        # branch. Effect parameters are mutable, so edit an isolated copy.
        if not self.live or not self.sending or self.before:
            return
        self.before = Selection(self.key, self.runtime, self.pref[self.key])
        if self.key in EFFECTS:
            self.runtime = EffectRuntime(self.key, self.runtime.params)
        self.describe()
        self.sync()

    def apply_draft(self):
        if not self.before or self.pending:
            return
        old = self.before
        self.before = None
        if self.live and self.sending:
            self.live.switch(self.runtime, settings=self.stream_settings())
        self.commit_voice(old.runtime)
        self.refresh_selection()

    def cancel_draft(self):
        if not self.before:
            return
        old = self.before
        discard = self.runtime
        self.key, self.runtime, self.before = old.key, old.runtime, None
        self.set_values(old.settings, switching=True)
        if self.live and not self.sending:
            self.live.switch(self.runtime, settings=self.stream_settings())
        self.release(discard)
        self.refresh_selection()

    def release(self, runtime):
        if runtime is None or runtime is self.runtime or runtime is self.cached:
            return
        if self.before and runtime is self.before.runtime:
            return
        if isinstance(runtime, EffectRuntime):
            runtime.close()
        else:
            self.pool.submit(runtime.close)

    def choose(self, key, *, settings=None, shortcut=False):
        if self.pending or self.calibrating or key not in self.names:
            return
        if shortcut and self.before:
            self.cancel_draft()
        duration = self.buffer.currentData()
        if settings is None and key == self.key and self.runtime and duration == self.block_ms:
            return
        self.save()
        data = self.pref.get(key, {}) if settings is None else settings
        stage = not shortcut and bool(self.before or self.live)
        if key in EFFECTS:
            self.activate(key, EffectRuntime(key, data.get("params")), data, stage)
            return
        path = self.paths[key]
        for worker in (self.cached, self.runtime if self.key in self.paths else None):
            if (
                worker
                and worker.folder == path
                and worker.ms == duration
                and worker.proc.is_alive()
            ):
                self.activate(key, worker, data, stage)
                return
        if not self.runtime:
            self.banner.name.setText(self.names[key][:22])
            self.banner.info.setText("Warming up on this PC…")
        self.pending_settings = (data, stage)
        self.launch(
            "load",
            lambda: Runtime(
                path, self.cancel.is_set, ms=duration, strength=data.get("strength", 0) / 100
            ),
            f"Preparing {self.names[key]}…",
        )

    def activate(self, key, runtime, settings=None, stage=False):
        old = self.runtime
        if stage and not self.before:
            self.before = Selection(self.key, old, self.tuning())
        self.runtime, self.key = runtime, key
        self.set_values(self.pref.get(key, {}) if settings is None else settings, switching=True)
        if self.live and not (self.before and self.sending):
            self.live.switch(runtime, settings=self.stream_settings())
        if not self.before:
            self.commit_voice(old)
        else:
            self.release(old)
        self.refresh_selection()

    def commit_voice(self, old):
        key = self.key
        if key in self.paths:
            previous = self.cached
            self.cached = self.runtime
            self.block_ms = self.buffer.currentData()
            if previous is not old:
                self.release(previous)
        self.release(old)
        self.pref["recent"] = [key] + [k for k in self.pref.get("recent", []) if k != key][:11]
        self.save()

    def refresh_selection(self):
        self.describe()
        if self.filter.currentIndex() == 2:
            self.draw_tiles()
        for item, tile in self.tiles.items():
            tile.selected = item == self.key
            tile.update()
        if not self.live:
            self.status.setText(self.ready_message())
        self.sync()

    def pick(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Import voice", "", "RVC model (*.zip *.pth *.index)"
        )
        if files:
            self.review([Path(f) for f in files])

    def dragEnterEvent(self, event):
        if not self.pending and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.review(
            [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        )

    def review(self, files):
        if self.pending or self.calibrating:
            return
        if any(not f.is_file() for f in files):
            return self.status.setText("Choose a local file that still exists.")
        models = [p for p in files if p.suffix.lower() in (".zip", ".pth")]
        indexes = [p for p in files if p.suffix.lower() == ".index"]
        if len(models) != 1 or len(indexes) > 1 or (indexes and models[0].suffix.lower() == ".zip"):
            return self.status.setText(
                "Choose one ZIP, or one .pth with an optional matching .index."
            )
        file = models[0]
        box = QDialog(self)
        box.setWindowTitle("Import local voice")
        box.setMinimumWidth(410)
        col = QVBoxLayout(box)
        col.setSpacing(12)
        col.addWidget(label(f"{file.name}    ·    {file.stat().st_size / 1e6:.1f} MB", "sub"))
        col.addWidget(label("Voice name"))
        name = QLineEdit(title(file.name))
        col.addWidget(name)
        check = QCheckBox("Include the matching retrieval index if available")
        check.setChecked(True)
        check.setEnabled(bool(indexes) or file.suffix.lower() == ".zip")
        col.addWidget(check)
        msg = label(
            "Import runs offline. Only use files you trust and have permission to use. The original stays where it is.",
            "sub",
        )
        msg.setWordWrap(True)
        col.addWidget(msg)
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(box.accept)
        btns.rejected.connect(box.reject)
        col.addWidget(btns)
        if box.exec():
            self.import_file(
                dict(
                    source=file,
                    label=name.text(),
                    index=check.isEnabled() and check.isChecked(),
                    loose=indexes[0] if indexes else None,
                )
            )

    def import_file(self, options):
        self.options = options
        self.launch(
            "import",
            lambda: install(**options, progress=self.messages.put, cancelled=self.cancel.is_set),
            "Starting import…",
        )

    def finish(self):
        pending, self.pending = self.pending, None
        try:
            result = pending.result()
            if self.cancel.is_set():
                if self.job in ("load", "tune"):
                    result.close()
                self.status.setText("Cancelled.")
                return
            if self.job == "tune":
                self.buffer.setCurrentIndex(BLOCKS.index(result.ms))
                self.activate(result.folder.name, result)
                report = assess_buffer(result.ms, result.timings)
                self.status.setText(
                    f"Selected {result.ms} ms. Processing p95 {report.p95:.1f} ms. {report.recommendation}"
                )
            elif self.job == "load":
                self.activate(result.folder.name, result, *self.pending_settings)
                avg = round(sum(result.timings) / len(result.timings))
                data = metadata(result.folder)
                hint = (
                    "Preview privately before sending."
                    if avg < self.block_ms
                    else "Try a larger buffer in Settings."
                )
                self.status.setText(
                    data.get("warning") or (self.ready_message() if avg < self.block_ms else hint)
                )
            elif "choices" in result:
                name, ok = QInputDialog.getItem(
                    self, "Choose voice", "Model", result["choices"], editable=False
                )
                if ok:
                    self.import_file({**self.options, "choice": name})
                else:
                    self.status.setText("Cancelled.")
            else:
                self.catalog()
                self.search.clear()
                self.filter.setCurrentIndex(0)
                self.status.setText(
                    ("Already imported. " if result.get("duplicate") else "Imported. ")
                    + (result.get("warning") or "Click its card to switch voices.")
                )
                if not self.live:
                    self.choose(Path(result["path"]).name)
        except Exception as e:
            self.status.setText((str(e) or "Voice worker failed. Try reloading.")[:240])
            if not self.runtime:
                self.banner.info.setText("Could not prepare this voice.")
        finally:
            if self.pending is None:
                self.buffer.setCurrentIndex(BLOCKS.index(self.block_ms))
            self.sync()

    def monitor_change(self, checked):
        if self.live:
            self.live.hear_self = checked
        self.save()

    def test_cable(self):
        if self.probe:
            self.end_test("Cable test stopped.")
            return
        if self.live or self.pending or self.calibrating or self.routed_to_cable:
            return
        self.stop_clips()
        self.probe_status.show()
        try:
            self.probe = CableCheck()
            self.probe.start(self.cable)
            self.probe_status.setText("Checking the return signal at CABLE Output…")
            self.sync()
        except Exception as exc:
            self.end_test(str(exc)[:185])

    def end_test(self, message):
        if self.probe:
            self.probe.stop()
            self.probe = None
        self.probe_status.setText(message)
        self.sync()

    def trigger(self, i, preview=False):
        if self.calibrating or self.closing or self.probe or not self.board.pads[i].loaded:
            return
        send = bool(self.live and self.sending)
        local = preview or self.board.monitor
        try:
            if local and self.monitor.currentData() is None:
                raise ValueError(
                    "Select a headset in Settings or turn off Headphones on the board."
                )
            if local and not self.live and self.idle is None:
                import sounddevice as sd

                output = self.monitor.currentData()
                if output not in devices()[1].values():
                    raise ValueError("Select physical headphones in Settings.")
                self.idle = sd.OutputStream(
                    callback=self.headphone_mix, **stream_options(output, "output")
                )
                self.idle.start()
            if not self.board.trigger(i, send=send, preview=preview):
                self.board_page.notify(
                    "Enable Headphones, use Preview, or enable Discord clips while sending."
                )
        except Exception as e:
            self.stop_clips()
            self.board_page.notify(str(e))
            self.status.setText(str(e))
        self.sync()

    def headphone_mix(self, out, frames, timing, status):
        out.fill(0)
        out[:] = limit_mix(self.board.render(frames, "local"))[:, None]

    def close_idle(self):
        if self.idle:
            stream, self.idle = self.idle, None
            try:
                stream.abort()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def stop_clips(self):
        if self.probe:
            self.end_test("Cable test stopped.")
        self.board.stop_all()
        self.close_idle()
        if hasattr(self, "cable"):
            self.sync()

    def arm(self, send):
        same = self.live is not None and self.sending == send
        if self.probe or (send and self.before and not same):
            return
        stay_muted = self.live is not None and self.live.muted
        self.disarm(keep_draft=not send and not same)
        if same or self.pending or not self.runtime:
            return
        self.save()
        self.sending = send
        live = Live(self.runtime)
        live.board = self.board
        live.monitor_device = self.monitor.currentData()
        live.hear_self = self.hear.isChecked()
        self.live = live
        self.adjust()
        try:
            if stay_muted:
                live.mute(True)
            live.start(
                self.mic.currentData(),
                self.cable.get("send") if send else self.monitor.currentData(),
                send=send,
            )
            self.mute.setChecked(stay_muted)
            self.mute.setText("Unmute mic" if stay_muted else "Mute mic")
            self.status.setText("Clips can still play." if stay_muted else "Starting microphone…")
        except Exception as exc:
            self.live = None
            self.status.setText(str(exc)[:180])
        self.sync()

    def toggle_mute(self, checked):
        if self.live:
            self.live.mute(checked)
            self.mute.setText("Unmute mic" if checked else "Mute mic")
            self.status.setText("Clips can still play." if checked else "Resuming…")
            self.sync()

    def disarm(self, *, keep_draft=False):
        self.stop_clips()
        if self.pending and self.job == "load" and self.live:
            self.cancel.set()
        if self.calibrating and getattr(self, "comparison", None):
            self.comparison.reject()
        if self.live:
            self.live.stop()
            self.live = None
            self.status.setText(self.ready_message())
        self.sending = False
        self.banner.levels.clear()
        self.banner.update()
        if not keep_draft and self.before:
            self.cancel_draft()
        self.mute.setChecked(False)
        self.mute.setText("Mute mic")
        self.sync()

    def tick(self):
        if self.closing:
            return
        self.board_page.tick()
        if self.calibrating:
            return
        if self.probe:
            message = self.probe.poll()
            if message:
                self.end_test(message)
        self.refresh_overlay()
        if self.idle and (not self.board.active or not self.idle.active):
            self.board.stop_route("local")
            self.close_idle()
        if getattr(self, "_pad_state", None) != (
            bool(self.board.active),
            bool(self.board.active_for("send")),
        ):
            self.sync()
        while not self.messages.empty():
            self.status.setText(self.messages.get())
        if self.pending and self.pending.done():
            self.finish()
        if self.live and not self.live.healthy():
            msg = self.live.error
            self.disarm()
            self.status.setText(msg[:220])
            self.rescan_timer.start(1250)
        if self.before and self.key in self.paths and not self.runtime.proc.is_alive():
            self.cancel_draft()
            self.status.setText("Could not prepare this voice. Try again.")
        if self.cached and not self.cached.proc.is_alive():
            if self.runtime is self.cached or (self.before and self.before.runtime is self.cached):
                self.disarm()
                self.runtime = None
                self.sync()
                self.status.setText("Worker exited. Select the voice again to reload it.")
            self.cached.close()
            self.cached = None
        live = self.live
        vals = (live.input_level, live.output_level) if live else (0, 0)
        for bar, val in zip(self.meters, vals):
            bar.setValue(max(0, min(100, round((20 * math.log10(max(val, 1e-5)) + 60) / 0.6))))
        self.diagnostics_tick = (self.diagnostics_tick + 1) % 10
        if live and not self.diagnostics_tick and not self.pending:
            report = live.performance()
            info = "Sending to CABLE Input" if self.sending else "Headphones only"
            message = (
                f"{info}   ·   Processing p95 {report.p95:.1f} ms   ·   Jitter {report.jitter:.1f} ms"
                f"   ·   {report.misses} dropouts in 10 s   ·   {live.output_underruns} total output underruns. "
                + report.recommendation
            )
            self.diagnostics.setText(message)
            self.meter_strip.setToolTip(message)
        if live or self.banner.levels:
            if live and not (self.before and self.sending):
                self.banner.levels.append(vals[1])
            else:
                self.banner.levels.clear()
            self.banner.update()
        if self.status.toolTip() != self.status.text():
            self.status.setToolTip(self.status.text())

    def actions(self):
        result = {
            "panic": "Stop everything",
            "mute": "Toggle microphone mute",
            "silence": "Stop all clips",
        }
        result.update(
            {
                f"pad:{i}": f"Pad {i + 1:02d}    ·    {p.name or 'Empty'}"
                for i, p in enumerate(self.board.pads)
            }
        )
        result.update({"voice:" + k: "Voice    ·    " + name for k, name in self.names.items()})
        result.update(
            {
                "snapshot:" + ident: "Snapshot    ·    "
                + item["name"]
                + "    ·    "
                + self.names[item["key"]]
                for ident, item in self.snapshots.items()
                if item["key"] in self.names
            }
        )
        return result

    def show_shortcuts(self):
        self.tabs.button(2).setText("Shortcuts  !" if self.failures else "Shortcuts")
        clear_layout(self.listkeys)
        for i, (key, name) in enumerate(self.actions().items()):
            self.listkeys.addWidget(label(name), i, 0)
            if key in self.failures:
                self.listkeys.addWidget(label("Unavailable", "sub"), i, 1)
            btn = button(
                self.keys.get(key) or "Assign…", lambda checked=False, k=key: self.bind(k), "small"
            )
            btn.setMinimumWidth(190)
            self.listkeys.addWidget(btn, i, 2)
        self.board_page.refresh(
            {i: self.keys.get(f"pad:{i}", "") for i in range(len(self.board.pads))}
        )

    def bind(self, key):
        dlg = BindDialog(self, self.actions()[key], self.keys.get(key, ""))
        while dlg.exec():
            sequence = dlg.value()
            try:
                if sequence:
                    code = parse_key(sequence)
                    if any(
                        other != key and val and parse_key(val) == code
                        for other, val in self.keys.items()
                    ):
                        raise ValueError(
                            "Already assigned in VoiceChanger. Clear the other shortcut first."
                        )
                if self.hooks:
                    self.hooks.register(key, sequence)
            except ValueError as e:
                dlg.note.setText(str(e))
                continue
            if sequence:
                self.keys[key] = sequence
            else:
                self.keys.pop(key, None)
            self.failures.pop(key, None)
            self.save()
            self.show_shortcuts()
            self.draw_tiles()
            break
        dlg.deleteLater()

    def dispatch(self, action):
        if self.closing:
            return
        if action == "panic":
            self.disarm()
        elif action == "silence":
            self.stop_clips()
        elif action == "mute" and self.live and not self.live.muted:
            # A modal window can never prevent silencing the microphone.
            self.mute.click()
        elif self.calibrating or QApplication.activeModalWidget() is not None:
            return
        elif action == "mute":
            self.mute.click()
        elif action.startswith("pad:"):
            self.trigger(int(action[4:]))
        elif action.startswith("voice:"):
            self.choose(action[6:], shortcut=True)
        elif action.startswith("snapshot:"):
            item = self.snapshots.get(action[9:])
            if item:
                self.choose(item["key"], settings=item["settings"], shortcut=True)

    def enable_desktop(self):
        self.hooks = WindowsHooks(self)
        QApplication.instance().installNativeEventFilter(self.hooks)
        for name in self.actions():
            if name in self.keys:
                try:
                    self.hooks.register(name, self.keys[name])
                except ValueError as e:
                    self.failures[name] = str(e)
        if self.failures:
            self.tabs.button(2).setText("Shortcuts  !")
            self.show_shortcuts()
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = install_tray(self)
        self.minimize.setEnabled(bool(self.tray))
        try:
            self.startup.setChecked(login())
            self.startup.setEnabled(True)
            self.startup.toggled.connect(self.change_login)
        except OSError:
            pass
        self.sync()

    def change_login(self, enabled):
        try:
            login(enabled)
        except OSError as e:
            self.startup.blockSignals(True)
            self.startup.setChecked(not enabled)
            self.startup.blockSignals(False)
            self.status.setText(str(e))

    def changeEvent(self, e):
        if (
            e.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self.tray
            and self.minimize.isChecked()
        ):
            QTimer.singleShot(0, self.hide)
        super().changeEvent(e)

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        self.closing = True
        self.timer.stop()
        self.rescan_timer.stop()
        if self.hooks:
            QApplication.instance().removeNativeEventFilter(self.hooks)
            self.hooks.shutdown()
        if self.tray:
            self.tray.hide()
        if self.overlay:
            self.overlay.close()
        self.disarm()
        self.cancel.set()
        self.save()
        self.board_page.shutdown()
        if self.pending and self.job in ("load", "tune"):

            def cleanup(job):
                if not job.cancelled() and job.exception() is None:
                    job.result().close()

            self.pending.add_done_callback(cleanup)
        if self.runtime and self.runtime is not self.cached:
            self.runtime.close()
        if self.cached:
            self.cached.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
        event.accept()


def run():
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(icon())
    key = "VoiceChanger-" + hashlib.sha256(str(HOME.resolve()).lower().encode()).hexdigest()[:24]
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    probe = QLocalSocket()
    probe.connectToServer(key)
    if probe.waitForConnected(250):
        probe.disconnectFromServer()
        return 0
    if not server.listen(key):
        return 1
    window = Main()

    def show_existing():
        while server.hasPendingConnections():
            connection = server.nextPendingConnection()
            connection.disconnectFromServer()
            connection.deleteLater()
        window.restore()

    server.newConnection.connect(show_existing)
    window.enable_desktop()
    if "--tray" not in sys.argv or not window.tray:
        window.show()
    code = app.exec()
    server.close()
    return code
