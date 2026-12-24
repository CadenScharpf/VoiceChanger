"""Windows desktop integration. Global keys never register for a plain letter."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QKeySequenceEdit,
    QLabel,
    QVBoxLayout,
    QMenu,
    QSystemTrayIcon,
)

DEFAULT_KEYS = {"panic": "Ctrl+Alt+Backspace", "mute": "Ctrl+Alt+M", "silence": "Ctrl+Alt+S"}
VK = {
    "Space": 32,
    "Backspace": 8,
    "Esc": 27,
    "Delete": 46,
    "Home": 36,
    "End": 35,
    "Up": 38,
    "Down": 40,
    "Left": 37,
    "Right": 39,
    "Insert": 45,
    "PgUp": 33,
    "PgDown": 34,
}
VK.update({ch: ord(ch) for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})
VK.update({"Del": 46, "Ins": 45})
VK.update({f"F{i}": 111 + i for i in range(1, 12)})
MODIFIERS = {"Ctrl": 2, "Alt": 1, "Shift": 4}
PORTABLE = QKeySequence.SequenceFormat.PortableText


def parse_key(text):
    parts = text.split("+")
    key = parts[-1]
    mods = parts[:-1]
    if (
        key not in VK
        or any(m not in MODIFIERS for m in mods)
        or len(set(mods)) != len(mods)
        or (VK[key] < 112 and "Ctrl" not in mods and "Alt" not in mods)
        or key == "F12"
    ):
        raise ValueError("Use Ctrl or Alt plus a letter, digit or navigation key, or use F1–F11.")
    return (0x4000 | sum(MODIFIERS[m] for m in mods), VK[key])


class BindDialog(QDialog):
    def __init__(self, parent, action, existing):
        super().__init__(parent)
        self.setWindowTitle("Global shortcut")
        self.setMinimumWidth(425)
        col = QVBoxLayout(self)
        col.setSpacing(15)
        title = QLabel(action)
        title.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(title)
        self.edit = QKeySequenceEdit(QKeySequence(existing, PORTABLE))
        self.edit.setMaximumSequenceLength(1)
        self.edit.setClearButtonEnabled(True)
        col.addWidget(self.edit)
        self.note = QLabel(
            "Press a combination here. Clear it to unbind.\nUse Ctrl or Alt with a letter or number, or F1–F11."
        )
        self.note.setWordWrap(True)
        col.addWidget(self.note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        col.addWidget(buttons)

    def value(self):
        return self.edit.keySequence().toString(PORTABLE)


class WindowsHooks(QAbstractNativeEventFilter):
    def __init__(self, window, user32=None):
        super().__init__()
        self.user = user32 if user32 is not None else ctypes.windll.user32
        self.window = window
        self.actions = {}
        self.codes = {}
        self.next = 0x400

    def register(self, name, sequence):
        """Only unregister a working binding after its replacement succeeds."""
        prior = next((k for k, v in self.actions.items() if v == name), None)
        if sequence:
            code = parse_key(sequence)
            if prior and self.codes[prior] == code:
                return
            if code in self.codes.values():
                raise ValueError("This shortcut is assigned to another action.")
            ident = self.next
            self.next = ident + 1 if ident < 0xAFFF else 0x400
            if not self.user.RegisterHotKey(None, ident, *code):
                raise ValueError("Windows or another app is using this shortcut.")
            self.actions[ident], self.codes[ident] = name, code
        if prior:
            self.user.UnregisterHotKey(None, prior)
            self.actions.pop(prior)
            self.codes.pop(prior)

    def shutdown(self):
        for i in self.actions:
            self.user.UnregisterHotKey(None, i)
        self.actions.clear()
        self.codes.clear()

    def nativeEventFilter(self, typ, ptr):
        msg = wintypes.MSG.from_address(int(ptr))
        if msg.message == 0x312 and msg.wParam in self.actions:
            key = self.actions[msg.wParam]
            QTimer.singleShot(0, lambda: self.window.dispatch(key))
            return True, 0
        if msg.message == 0x218:  # WM_POWERBROADCAST
            if msg.wParam == 4:
                self.window.disarm()
            elif msg.wParam in (7, 18):
                self.window.rescan_timer.start(1200)
        if msg.message == 0x219 and msg.wParam == 7:  # DBT_DEVNODES_CHANGED
            self.window.rescan_timer.start(1100)
        return False, 0


def startup_command():
    root = Path(__file__).resolve().parents[1]
    return subprocess.list2cmdline(
        [str(Path(sys.executable).with_name("pythonw.exe")), str(root / "app.py"), "--tray"]
    )


def login(enabled=None):
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Run",
        0,
        winreg.KEY_READ if enabled is None else winreg.KEY_READ | winreg.KEY_SET_VALUE,
    ) as key:
        try:
            old = winreg.QueryValueEx(key, "VoiceChanger")[0]
        except FileNotFoundError:
            old = ""
        if enabled is None:
            return old == startup_command()
        if enabled:
            winreg.SetValueEx(key, "VoiceChanger", 0, winreg.REG_SZ, startup_command())
        elif old == startup_command():
            winreg.DeleteValue(key, "VoiceChanger")


def install_tray(window):
    tray = QSystemTrayIcon(window.windowIcon(), window)
    menu = QMenu(window)
    menu.addAction("Show VoiceChanger", window.restore)
    menu.addSeparator()
    menu.addAction("Toggle microphone mute", window.mute.click)
    menu.addAction("Stop all sounds", window.stop_clips)
    menu.addAction("Stop everything", window.disarm)
    menu.addSeparator()
    menu.addAction("Quit", window.close)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda why: (
            window.restore()
            if why
            in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick)
            else None
        )
    )
    tray.show()
    return tray
