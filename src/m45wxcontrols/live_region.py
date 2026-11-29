"""Native screen-reader announcements for running wxPython applications.

Use ``LiveRegion(window).speak(text)`` or the module-level ``speak(text)``.
Calls must run on the wx main thread; worker threads can use ``wx.CallAfter``.
No focus changes, synthetic key presses, or speech engines are involved.
"""

import ctypes
from ctypes.util import find_library
from enum import Enum
import sys
from uuid import UUID

import wx

__all__ = ["LiveRegion", "LiveRegionError", "Priority", "speak"]


class Priority(str, Enum):
    """Requested urgency. The screen reader ultimately controls presentation."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class LiveRegionError(RuntimeError):
    """The native announcement API is unavailable or rejected a notification."""


def _function(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = list(arguments)
    return function


def _check_hresult(result, operation):
    if result < 0:
        raise LiveRegionError(f"{operation} failed (HRESULT 0x{result & 0xffffffff:08X}).")


# COM can retain a provider after speak returns. Keep its Python callbacks alive
# until the last native Release, independently of the LiveRegion's lifetime.
_windows_providers = {}


def _create_windows_provider(hwnd, host_provider):
    """Create the seven-method IRawElementProviderSimple COM vtable.

    The host provider only supplies fallback window properties; notifications
    are raised on our own server-side provider, as required by UI Automation.
    """
    pointer = ctypes.c_void_p
    out_pointer = ctypes.POINTER(pointer)
    hresult = ctypes.c_long
    callback = ctypes.WINFUNCTYPE
    unknown_iid = UUID("00000000-0000-0000-c000-000000000046").bytes_le
    provider_iid = UUID("d6dd68d1-86fd-4332-8666-9abedea2d24c").bytes_le
    references = 1

    class Provider(ctypes.Structure):
        _fields_ = [("vtable", ctypes.POINTER(pointer))]

    @callback(hresult, pointer, pointer, out_pointer)
    def query_interface(this, iid, result):
        nonlocal references
        result[0] = None
        if ctypes.string_at(iid, 16) not in (unknown_iid, provider_iid):
            return -2147467262  # E_NOINTERFACE
        references += 1
        result[0] = this
        return 0

    @callback(ctypes.c_ulong, pointer)
    def add_ref(this):
        nonlocal references
        references += 1
        return references

    @callback(ctypes.c_ulong, pointer)
    def release(this):
        nonlocal references
        references -= 1
        if references == 0:
            _windows_providers.pop(ctypes.addressof(instance), None)
        return references

    @callback(hresult, pointer, ctypes.POINTER(ctypes.c_int))
    def options(this, result):
        result[0] = 2  # ProviderOptions_ServerSideProvider
        return 0

    @callback(hresult, pointer, ctypes.c_int, out_pointer)
    def pattern(this, pattern_id, result):
        result[0] = None  # No additional control patterns.
        return 0

    @callback(hresult, pointer, ctypes.c_int, pointer)
    def property_value(this, property_id, result):
        # VT_EMPTY asks UIA to obtain the property from the HWND host provider.
        # VARIANT includes a two-pointer BRECORD union on 64-bit Windows.
        ctypes.memset(result, 0, 8 + max(8, 2 * ctypes.sizeof(pointer)))
        return 0

    @callback(hresult, pointer, out_pointer)
    def host(this, result):
        return host_provider(hwnd, result)

    callbacks = (query_interface, add_ref, release, options, pattern, property_value, host)
    vtable = (pointer * len(callbacks))(
        *(ctypes.cast(method, pointer).value for method in callbacks)
    )
    instance = Provider(vtable)
    # A cycle keeps the callback thunk alive through its own final Release;
    # normal cyclic GC can reclaim it after that callback has returned.
    instance._callbacks = callbacks
    address = ctypes.cast(ctypes.pointer(instance), pointer)
    _windows_providers[address.value] = (instance, vtable, callbacks)
    return address


class _WindowsBackend:
    """Send UIA notification events from a server-side provider for the window."""

    supports_priority = True

    def __init__(self):
        pointer = ctypes.c_void_p
        out_pointer = ctypes.POINTER(pointer)
        # Keep DLLs alive for as long as their function pointers are used.
        self.uia = ctypes.WinDLL("UIAutomationCore.dll")
        self.oleaut = ctypes.WinDLL("oleaut32.dll")
        self.ole32 = ctypes.WinDLL("ole32.dll")
        self.initialize = _function(
            self.ole32, "CoInitializeEx", ctypes.c_long, pointer, ctypes.c_uint32
        )
        self.uninitialize = _function(self.ole32, "CoUninitialize", None)
        self.host_provider = _function(
            self.uia, "UiaHostProviderFromHwnd", ctypes.c_long, pointer, out_pointer,
        )
        self.notify = _function(
            self.uia, "UiaRaiseNotificationEvent", ctypes.c_long,
            pointer, ctypes.c_int, ctypes.c_int, pointer, pointer,
        )
        # These arguments are BSTRs (with length prefixes), not wchar_t pointers.
        self.allocate = _function(
            self.oleaut, "SysAllocString", pointer, ctypes.c_wchar_p
        )
        self.free = _function(self.oleaut, "SysFreeString", None, pointer)

    @staticmethod
    def _release(pointer):
        if pointer.value:
            vtable = ctypes.cast(
                pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            ).contents
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
            release(pointer)

    def speak(self, window, text, priority):
        # Balance both S_OK and S_FALSE. An existing MTA is also usable.
        initialized = self.initialize(None, 2)  # COINIT_APARTMENTTHREADED
        if initialized != -2147417850:  # RPC_E_CHANGED_MODE
            _check_hresult(initialized, "CoInitializeEx")
        provider = ctypes.c_void_p()
        message = activity = None
        try:
            provider = _create_windows_provider(window.GetHandle(), self.host_provider)
            message = self.allocate(text)
            activity = self.allocate("m45wxcontrols.live_region")
            if not message or not activity:
                raise LiveRegionError("Could not allocate UI Automation notification strings.")
            # Other; ImportantAll / All. UIA has no separate low urgency level.
            processing = 0 if priority is Priority.HIGH else 2
            _check_hresult(self.notify(
                provider, 4, processing, message, activity
            ), "UiaRaiseNotificationEvent")
        finally:
            if activity:
                self.free(activity)
            if message:
                self.free(message)
            self._release(provider)
            if initialized >= 0:
                self.uninitialize()


class _MacBackend:
    supports_priority = True

    def __init__(self):
        # PyObjC handles Objective-C objects and the userInfo dictionary safely.
        import AppKit

        self.appkit = AppKit

    def speak(self, window, text, priority):
        kit = self.appkit
        levels = {
            Priority.LOW: kit.NSAccessibilityPriorityLow,
            Priority.NORMAL: kit.NSAccessibilityPriorityMedium,
            Priority.HIGH: kit.NSAccessibilityPriorityHigh,
        }
        # NSApplication is a documented source for announcement notifications.
        kit.NSAccessibilityPostNotificationWithUserInfo(
            kit.NSApplication.sharedApplication(),
            kit.NSAccessibilityAnnouncementRequestedNotification,
            {
                kit.NSAccessibilityAnnouncementKey: text,
                kit.NSAccessibilityPriorityKey: levels[priority],
            },
        )


class _LinuxBackend:
    """Emit on the existing GtkWidget's AtkObject through the AT-SPI bridge."""

    def __init__(self):
        if "gtk3" not in wx.PlatformInfo:
            raise LiveRegionError("Linux announcements require a wxGTK 3 build.")
        self.gtk = self._load("gtk-3")
        self.atk = self._load("atk-1.0")
        self.gobject = self._load("gobject-2.0")
        self.get_accessible = _function(
            self.gtk, "gtk_widget_get_accessible", ctypes.c_void_p, ctypes.c_void_p
        )
        get_type = _function(self.atk, "atk_object_get_type", ctypes.c_size_t)
        # Register the class before looking up signals (not just its GType).
        class_ref = _function(
            self.gobject, "g_type_class_ref", ctypes.c_void_p, ctypes.c_size_t
        )
        class_unref = _function(
            self.gobject, "g_type_class_unref", None, ctypes.c_void_p
        )
        lookup = _function(
            self.gobject, "g_signal_lookup", ctypes.c_uint,
            ctypes.c_char_p, ctypes.c_size_t,
        )
        object_type = get_type()
        klass = class_ref(object_type)
        try:
            self.supports_priority = bool(lookup(b"notification", object_type))
            if not self.supports_priority and not lookup(b"announcement", object_type):
                raise LiveRegionError("Screen-reader announcements require ATK 2.46 or newer.")
        finally:
            class_unref(klass)
        # g_signal_emit_by_name is variadic; declare only the fixed arguments.
        self.emit = _function(
            self.gobject, "g_signal_emit_by_name", None,
            ctypes.c_void_p, ctypes.c_char_p,
        )

    @staticmethod
    def _load(name):
        path = find_library(name)
        if not path:
            raise LiveRegionError(f"Required native library {name!r} was not found.")
        return ctypes.CDLL(path)

    def speak(self, window, text, priority):
        # Phoenix GetHandle() returns an XID/wl_surface, unlike C++ wxWidgets.
        # Only GetGtkWidget() supplies the GtkWidget* required by GTK. SIP wraps
        # void* in a voidptr object; convert to a pointer-sized Python integer.
        widget = window.GetGtkWidget()
        if widget is None or not int(widget):
            raise LiveRegionError("The wx window has no native GTK widget.")
        accessible = self.get_accessible(int(widget))
        if not accessible:
            raise LiveRegionError("The wx window has no native ATK accessibility object.")
        encoded = ctypes.c_char_p(text.encode("utf-8"))
        if self.supports_priority:
            politeness = 2 if priority is Priority.HIGH else 1
            self.emit(accessible, b"notification", encoded, ctypes.c_int(politeness))
        else:
            self.emit(accessible, b"announcement", encoded)


class LiveRegion:
    """Send native accessibility notifications without moving keyboard focus.

    Args:
        parent: Existing wx window used as the event source. If omitted, the
            current application's top window is resolved for each call.

    A running wx application and a live native window are required. Backends
    are loaded lazily, so importing this module has no native side effects.
    Unsupported platforms, missing libraries and native failures raise
    :class:`LiveRegionError`. Delivery is controlled by each screen reader;
    successful posting does not guarantee speech or imply a connected reader.
    """

    def __init__(self, parent=None):
        if parent is not None and not isinstance(parent, wx.Window):
            raise TypeError("parent must be a wx.Window or None")
        self.parent = parent
        self._backend = None

    def _get_backend(self):
        if not wx.IsMainThread():
            raise LiveRegionError("Call LiveRegion on the wx main thread (use wx.CallAfter).")
        if self._backend is None:
            try:
                if sys.platform == "win32":
                    backend = _WindowsBackend()
                elif sys.platform == "darwin":
                    backend = _MacBackend()
                elif sys.platform.startswith("linux"):
                    backend = _LinuxBackend()
                else:
                    raise LiveRegionError(f"Unsupported platform: {sys.platform}")
            except (OSError, ImportError, AttributeError) as error:
                raise LiveRegionError(f"Native announcements are unavailable: {error}") from error
            self._backend = backend
        return self._backend

    @property
    def supports_priority(self):
        """Whether the backend distinguishes high from normal urgency.

        Windows and Linux map low to normal; macOS has three distinct levels.
        ATK 2.46–2.49 accepts announcements but ignores the requested priority.
        """
        return self._get_backend().supports_priority

    def speak(self, text, priority=Priority.NORMAL):
        """Post text with ``low``, ``normal`` or ``high`` urgency.

        Returns True after posting, or False for empty/whitespace-only text.
        Invalid arguments raise TypeError/ValueError. Native errors raise
        LiveRegionError. The return value does not confirm audible delivery.
        Call from the wx main thread, after the source window is created.
        """
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        if "\0" in text:
            raise ValueError("text must not contain NUL characters")
        priority = Priority(priority)
        if not text.strip():
            return False
        if not wx.IsMainThread():
            raise LiveRegionError("Call speak on the wx main thread (use wx.CallAfter).")
        app = wx.GetApp()
        if app is None:
            raise LiveRegionError("A running wx.App is required.")
        # Do not substitute the top window for an explicitly supplied dead parent.
        window = self.parent if self.parent is not None else app.GetTopWindow()
        if not window or window.IsBeingDeleted():
            raise LiveRegionError("A live wx window with a native handle is required.")
        # GTK validates its GtkWidget* in the backend. A display-server handle
        # is neither needed by ATK nor necessarily available on every backend.
        if not sys.platform.startswith("linux") and not window.GetHandle():
            raise LiveRegionError("A live wx window with a native handle is required.")
        self._get_backend().speak(window, text, priority)
        return True


_default_region = LiveRegion()


def speak(text, priority=Priority.NORMAL):
    """Announce using the current wx.App top window; see :meth:`LiveRegion.speak`."""
    return _default_region.speak(text, priority)
