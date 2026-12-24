"""Windows desktop integrations with fake Win32 APIs and in-memory events only."""

import ctypes
import sys
import unittest
from ctypes import wintypes
from unittest.mock import MagicMock, Mock, call, patch

from voicechanger import desktop


class Shortcuts(unittest.TestCase):
    def test_nonrepeating_key_codes(self):
        for text, modifiers, vk in [
            ("F1", 0, 112),
            ("Ctrl+Alt+Backspace", 3, 8),
            ("Ctrl+Shift+4", 6, ord("4")),
            ("Alt+M", 1, ord("M")),
            ("Ctrl+Alt+Shift+Home", 7, 36),
        ]:
            with self.subTest(text=text):
                self.assertEqual(desktop.parse_key(text), (0x4000 | modifiers, vk))

    def test_unsafe_or_ambiguous_sequences_rejected(self):
        for key in [
            "",
            "A",
            "Shift+Q",
            "0",
            "Space",
            "Ctrl+Ctrl+M",
            "F12",
            "Ctrl+F12",
            "Meta+P",
            "Ctrl+Alt",
            "Shift++",
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                desktop.parse_key(key)

    def test_default_actions_have_distinct_shortcuts(self):
        codes = {desktop.parse_key(key) for key in desktop.DEFAULT_KEYS.values()}
        self.assertEqual(len(codes), len(desktop.DEFAULT_KEYS))


class NativeEvents(unittest.TestCase):
    def setUp(self):
        self.window = Mock()
        self.user = Mock()
        self.user.RegisterHotKey.return_value = True
        self.hooks = desktop.WindowsHooks(self.window, user32=self.user)
        self.addCleanup(self.hooks.shutdown)

    def message(self, code, param):
        event = wintypes.MSG()
        event.message = code
        event.wParam = param
        return self.hooks.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(event))

    def test_assignment_replacement_and_unbind(self):
        self.hooks.register("pad:1", "Ctrl+1")
        first = self.user.RegisterHotKey.call_args.args[1]
        self.hooks.register("pad:1", "Ctrl+1")
        self.user.RegisterHotKey.assert_called_once()
        self.hooks.register("pad:1", "Ctrl+2")
        second = self.user.RegisterHotKey.call_args.args[1]
        self.assertNotEqual(first, second)
        self.assertEqual(
            self.user.method_calls[-2:],
            [
                call.RegisterHotKey(None, second, 0x4002, ord("2")),
                call.UnregisterHotKey(None, first),
            ],
        )
        self.hooks.register("pad:1", "")
        self.user.UnregisterHotKey.assert_called_with(None, second)
        self.assertFalse(self.hooks.actions or self.hooks.codes)

    def test_os_conflict_or_local_duplicate_preserves_working_assignment(self):
        self.hooks.register("mute", "Ctrl+Alt+M")
        saved = self.hooks.actions.copy()
        with self.assertRaisesRegex(ValueError, "another action"):
            self.hooks.register("pad:0", "Alt+Ctrl+M")
        self.user.RegisterHotKey.assert_called_once()
        self.user.RegisterHotKey.return_value = False
        with self.assertRaisesRegex(ValueError, "another app"):
            self.hooks.register("mute", "Ctrl+Alt+S")
        self.user.UnregisterHotKey.assert_not_called()
        self.assertEqual(self.hooks.actions, saved)

    def test_messages_dispatch_only_registered_actions_and_shutdown_is_idempotent(self):
        self.hooks.register("panic", "Ctrl+Alt+Backspace")
        ident = self.user.RegisterHotKey.call_args.args[1]
        with patch.object(desktop, "QTimer") as timer:
            self.assertFalse(self.message(0x312, ident + 1)[0])
            timer.singleShot.assert_not_called()
            self.assertTrue(self.message(0x312, ident)[0])
            self.window.dispatch.assert_not_called()
            timer.singleShot.call_args.args[1]()
            self.window.dispatch.assert_called_once_with("panic")
            self.hooks.shutdown()
            self.hooks.shutdown()
            self.user.UnregisterHotKey.assert_called_once_with(None, ident)
            self.assertFalse(self.message(0x312, ident)[0])
            timer.singleShot.assert_called_once()

    def test_suspend_disarms_and_resume_and_device_changes_schedule_rescan(self):
        self.message(0x218, 4)
        self.window.disarm.assert_called_once()
        self.window.rescan_timer.start.assert_not_called()
        for event in [(0x218, 7), (0x218, 18), (0x219, 7)]:
            self.message(*event)
        self.assertEqual(self.window.rescan_timer.start.call_count, 3)
        self.window.disarm.assert_called_once()


class Startup(unittest.TestCase):
    def test_disabled_startup_does_not_remove_another_installation(self):
        registry = MagicMock()
        registry.QueryValueEx.return_value = ("other-command", 1)
        with patch.dict(sys.modules, {"winreg": registry}):
            self.assertFalse(desktop.login())
            desktop.login(False)
        registry.DeleteValue.assert_not_called()
        registry.SetValueEx.assert_not_called()
