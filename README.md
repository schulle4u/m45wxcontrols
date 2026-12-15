# M45wxControls
Custom control wrappers for wxPython by M45Development.

This package contains custom wrappers for existing wxPython controls, primarily to work around GUI limitations and solve accessibility issues. As these modules were built for my own projects, the supported features are likely to be incomplete. However, feel free to open an issue or contribute missing features as a pull request. 

## Installation

This package needs Python 3.11 or higher (compatible with Python 3.15+). Install into your project environment: 

```
pip install m45wxcontrols
```

Then import one of the provided controls, e.g.: 

```
from m45wxcontrols import AccessibleListbook, AccessibleSpinCtrl, UniversalListCtrl
```

## Controls

Below is an overview of all the control wrappers currently available. The full API documentation can be found in the 'docs' folder. 

### AccessibleListbook
Accessible `wx.Listbook`-style control using wx.ListBox for page selection.

The category list is a plain `wx.ListBox`, which is easier to use with screen readers on platforms where `wx.ListCtrl` accessibility is limited. Pages are ordinary `wx.Window` instances that are shown when their matching list entry is selected.

The following arguments are available: 

* `parent`: Parent wx window.
* `id`: Window id.
* `pos`: Initial position.
* `size`: Initial size.
* `style`: `wx.Panel` style flags.
* `name`: Control name.
* `list_width`: Width of the category list in pixels.

### AccessibleSpinCtrl
An accessible floating-point spin control composed of wx widgets. Can be used as a more accessible alternative to `wx.SpinCtrlDouble`.

The control exposes a labeled text field as the primary interaction point and keeps a wx.SpinButton in sync for mouse users. Arrow keys on the text field adjust the value directly, which makes the widget easier to use with screen readers. 

The following arguments are available: 

* `parent`: Parent wx window that owns the child controls.
* `label_text`: Label shown next to the text field and used as its accessible name.
* `initial_val`: Initial numeric value displayed in the control.
* `min_val`: Minimum allowed value.
* `max_val`: Maximum allowed value.
* `inc`: Increment used by the spin button and Up/Down arrow keys.

### CustomTextEntryDialog
Text entry dialog with custom button labels.

The dialog mirrors the simple wx.TextEntryDialog workflow while allowing callers to provide custom OK and Cancel labels.

**Note**: Use `wx.Locale` if you only require the default labels to be translated correctly. 

The following arguments are available: 

* `parent`: Parent window (MainFrame)
* `message`: text input message
* `caption`: text input caption
* `default_value`: optional default value
* `ok_label`: optional OK button label (default: `&OK`)
* `cancel_label`: optional cancel button label (default: `&Cancel`)

### UniversalListCtrl
Cross-platform list wrapper with optional checkbox support.

By default, `wx.ListCtrl` is used on Windows, while `wx.dataview.DataViewListCtrl` is used on Linux and macOS for better accessibility. The wrapper normalizes list operations used by applications so callers do not need to branch on the active control type.

The following arguments are available: 

* `parent`: Parent wx window.
* `size`: Initial control size (default: `wx.DefaultSize`).
* `style`: wx style flags applied to the underlying list control (default: `wx.LC_REPORT | wx.BORDER_SUNKEN`).
* `checkboxes`: Whether rows should support checked/unchecked state (default: False).
* `list_type`: `"auto"` selects the control by platform (default), `"dataview"` forces `DataViewListCtrl`, and `"list"` forces `wx.ListCtrl`. Invalid values raise `ValueError`.

Run `python examples/universal_list_demo.py --list-type dataview` (or `auto` / `list`) to try each selection in the demo.

### LiveRegion

Native screen-reader notifications without moving focus. After creating a
`wx.App` and its main window, call:

```python
from m45wxcontrols import LiveRegion, Priority, speak

region = LiveRegion(frame)  # Existing wx window; omit to use wx.App.GetTopWindow().
region.speak("Download complete.")
region.speak("Connection lost.", priority=Priority.HIGH)
speak("Changes saved.", priority="low")  # Module-level convenience function.
```

Call on the wx main thread; from a worker use
`wx.CallAfter(region.speak, "Download complete.")`.
`speak` returns `True` after posting, or `False` for blank text. Missing native
APIs or invalid window lifetimes raise `LiveRegionError`. Successful posting
does not confirm that a screen reader is connected or that the message was spoken.

| Platform | Native API | Priorities |
| --- | --- | --- |
| Windows 10 1709+ | UI Automation `UiaRaiseNotificationEvent` with a server-side provider | High: ImportantAll; low/normal: All |
| macOS | AppKit `NSAccessibilityAnnouncementRequestedNotification` via PyObjC | Low, medium, high |
| Linux (wxGTK 3) | ATK `notification` (2.50+) or `announcement` (2.46+) on the window's accessibility object | 2.50+: high/assertive, low and normal/polite; older versions ignore priority |

`region.supports_priority` reports whether high and normal can be distinguished.
Priorities are requests; each screen reader controls actual queuing and interruption.
On Linux the desktop AT-SPI accessibility bridge must be enabled; events are
available to all subscribed AT-SPI clients. ATK below 2.46 is unsupported.
The macOS PyObjC dependency is installed automatically on macOS; Windows and
Linux use `ctypes` with system libraries. Importing the module loads no native backend.

Run `python examples/live_region_demo.py` with an active screen reader to try it.
API references: [Microsoft UI Automation](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationcoreapi/nf-uiautomationcoreapi-uiaraisenotificationevent),
[Apple announcements](https://developer.apple.com/documentation/AppKit/NSAccessibility-swift.struct/Notification/announcementRequested?language=objc),
and [ATK notifications](https://docs.gtk.org/atk/signal.Object.notification.html).

## License

MIT License - See LICENSE file for details

## Contributing

Contributions are welcome! Please feel free to submit pull requests or open issues for bugs and feature requests.

