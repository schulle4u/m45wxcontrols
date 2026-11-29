"""Contract tests without requiring active screen readers or foreign OS libraries."""

import ctypes
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from m45wxcontrols import live_region as module


class LiveRegionTests(unittest.TestCase):
    def setUp(self):
        self.window = Mock()
        self.window.IsBeingDeleted.return_value = False
        self.window.GetHandle.return_value = 123
        self.app = Mock()
        self.app.GetTopWindow.return_value = self.window
        self.region = module.LiveRegion()
        self.backend = Mock(supports_priority=True)
        self.region._backend = self.backend
        self.main_thread = patch.object(module.wx, "IsMainThread", return_value=True)
        self.get_app = patch.object(module.wx, "GetApp", return_value=self.app)
        self.main_thread.start()
        self.get_app.start()
        self.addCleanup(self.main_thread.stop)
        self.addCleanup(self.get_app.stop)

    def test_priorities_and_unicode(self):
        for priority in module.Priority:
            self.assertTrue(self.region.speak("Grüße 😀", priority.value))
            self.backend.speak.assert_called_with(self.window, "Grüße 😀", priority)

    def test_blank_text_does_not_post(self):
        self.assertFalse(self.region.speak(" \n\t"))
        self.backend.speak.assert_not_called()

    def test_validation(self):
        with self.assertRaises(TypeError):
            self.region.speak(None)
        with self.assertRaises(ValueError):
            self.region.speak("embedded\0NUL")
        with self.assertRaises(ValueError):
            self.region.speak("message", "urgent")
        with self.assertRaises(TypeError):
            module.LiveRegion(object())

    def test_worker_thread_rejected(self):
        with patch.object(module.wx, "IsMainThread", return_value=False):
            with self.assertRaises(module.LiveRegionError):
                self.region.speak("message")
        self.backend.speak.assert_not_called()

    def test_missing_app_or_window_rejected(self):
        with patch.object(module.wx, "GetApp", return_value=None):
            with self.assertRaises(module.LiveRegionError):
                self.region.speak("message")
        self.app.GetTopWindow.return_value = None
        with self.assertRaises(module.LiveRegionError):
            self.region.speak("message")
        self.backend.speak.assert_not_called()

    def test_destroying_window_rejected(self):
        self.window.IsBeingDeleted.return_value = True
        with self.assertRaises(module.LiveRegionError):
            self.region.speak("message")
        self.backend.speak.assert_not_called()

    def test_linux_does_not_require_display_server_handle(self):
        self.window.GetHandle.return_value = 0
        with patch.object(module.sys, "platform", "linux"):
            self.assertTrue(self.region.speak("message"))
        self.window.GetHandle.assert_not_called()
        self.backend.speak.assert_called_once()

    def test_top_window_is_resolved_each_time(self):
        self.region.speak("first")
        second = Mock()
        second.IsBeingDeleted.return_value = False
        second.GetHandle.return_value = 456
        self.app.GetTopWindow.return_value = second
        self.region.speak("second")
        self.backend.speak.assert_called_with(second, "second", module.Priority.NORMAL)

    def test_no_fallback_for_dead_explicit_parent(self):
        dead = Mock()
        dead.IsBeingDeleted.return_value = True
        self.region.parent = dead
        with self.assertRaises(module.LiveRegionError):
            self.region.speak("message")
        self.app.GetTopWindow.assert_not_called()

    def test_lazy_backend_and_missing_library(self):
        with patch.object(module.sys, "platform", "darwin"):
            with patch.object(module, "_MacBackend", side_effect=ImportError("AppKit")) as factory:
                region = module.LiveRegion()
                factory.assert_not_called()
                with self.assertRaisesRegex(module.LiveRegionError, "AppKit"):
                    region.speak("message")

    def test_module_convenience(self):
        with patch.object(module, "_default_region", self.region):
            self.assertTrue(module.speak("hello", "high"))
        self.backend.speak.assert_called_with(self.window, "hello", module.Priority.HIGH)


class NativeContractTests(unittest.TestCase):
    def linux_backend(self, notification, announcement):
        gtk, atk, gobject = Mock(), Mock(), Mock()
        gtk.gtk_widget_get_accessible.return_value = 456
        atk.atk_object_get_type.return_value = 123
        gobject.g_signal_lookup.side_effect = lambda name, _: {
            b"notification": notification, b"announcement": announcement,
        }[name]
        with patch.object(module.wx, "PlatformInfo", ("gtk3",)):
            with patch.object(module._LinuxBackend, "_load", side_effect=[gtk, atk, gobject]):
                return module._LinuxBackend(), gobject

    def test_linux_notification_priority_and_utf8(self):
        backend, library = self.linux_backend(1, 1)
        window = Mock()
        window.GetHandle.return_value = 789
        # Match the SIP voidptr returned by GetGtkWidget, including 64-bit bits.
        widget_address = 0x123456781234
        window.GetGtkWidget.return_value = module.wx.siplib.voidptr(widget_address)
        for priority, expected in [(module.Priority.LOW, 1), (module.Priority.HIGH, 2)]:
            backend.speak(window, "Grüße 😀", priority)
            args = library.g_signal_emit_by_name.call_args.args
            self.assertEqual(args[:2], (456, b"notification"))
            self.assertEqual(args[2].value, "Grüße 😀".encode())
            self.assertEqual(args[3].value, expected)
        backend.get_accessible.assert_called_with(widget_address)
        window.GetHandle.assert_not_called()
        self.assertTrue(backend.supports_priority)

    def test_linux_older_signal_has_no_priority_argument(self):
        backend, library = self.linux_backend(0, 1)
        window = Mock()
        window.GetGtkWidget.return_value = 789
        backend.speak(window, "message", module.Priority.HIGH)
        args = library.g_signal_emit_by_name.call_args.args
        self.assertEqual(len(args), 3)
        self.assertEqual(args[1], b"announcement")
        self.assertFalse(backend.supports_priority)

    def test_linux_missing_widget_does_not_call_gtk(self):
        backend, library = self.linux_backend(1, 1)
        for widget in (None, 0, module.wx.siplib.voidptr(0)):
            window = Mock()
            window.GetGtkWidget.return_value = widget
            with self.assertRaisesRegex(module.LiveRegionError, "no native GTK widget"):
                backend.speak(window, "message", module.Priority.NORMAL)
        backend.get_accessible.assert_not_called()
        library.g_signal_emit_by_name.assert_not_called()

    def test_linux_unsupported_atk(self):
        with self.assertRaisesRegex(module.LiveRegionError, "ATK 2.46"):
            self.linux_backend(0, 0)

    def test_mac_notification_payload(self):
        kit = SimpleNamespace(
            NSAccessibilityPriorityLow=10, NSAccessibilityPriorityMedium=50,
            NSAccessibilityPriorityHigh=90, NSAccessibilityAnnouncementKey="text",
            NSAccessibilityPriorityKey="priority",
            NSAccessibilityAnnouncementRequestedNotification="announcement",
            NSApplication=Mock(), NSAccessibilityPostNotificationWithUserInfo=Mock(),
        )
        with patch.dict(sys.modules, AppKit=kit):
            backend = module._MacBackend()
        for priority, expected in zip(module.Priority, (10, 50, 90)):
            backend.speak(Mock(), "Grüße 😀", priority)
            kit.NSAccessibilityPostNotificationWithUserInfo.assert_called_with(
                kit.NSApplication.sharedApplication(), "announcement",
                {"text": "Grüße 😀", "priority": expected},
            )

    @unittest.skipUnless(sys.platform == "win32", "Windows ctypes calling convention")
    def test_windows_failure_releases_bstrs_and_interfaces(self):
        backend = module._WindowsBackend()
        backend.initialize = Mock(return_value=0)
        backend.uninitialize = Mock()

        backend.allocate = Mock(side_effect=[456, 789])
        backend.free = Mock()
        backend.notify = Mock(return_value=-2147467259)
        with self.assertRaisesRegex(module.LiveRegionError, "80004005"):
            backend.speak(Mock(), "message", module.Priority.HIGH)
        self.assertEqual([call.args[0] for call in backend.free.call_args_list], [789, 456])
        self.assertFalse(module._windows_providers)
        backend.uninitialize.assert_called_once()
        self.assertEqual(backend.notify.call_args.args[1:3], (4, 0))


if __name__ == "__main__":
    unittest.main()
