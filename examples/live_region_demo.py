"""Run with: python examples/live_region_demo.py (with a screen reader active)."""

import wx

from m45wxcontrols import LiveRegion, LiveRegionError


class LiveRegionDemo(wx.Frame):
    def __init__(self):
        super().__init__(None, title="Native screen-reader announcements", size=(600, 300))
        self.region = LiveRegion(self)
        panel = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(panel, label="&Announcement:"), 0, wx.ALL, 8)
        self.message = wx.TextCtrl(panel, value="The operation has finished.")
        layout.Add(self.message, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        layout.Add(wx.StaticText(panel, label="&Priority:"), 0, wx.ALL, 8)
        self.priority = wx.Choice(panel, choices=["low", "normal", "high"])
        self.priority.SetSelection(1)
        layout.Add(self.priority, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        announce = wx.Button(panel, label="&Speak")
        announce.Bind(wx.EVT_BUTTON, self.on_speak)
        layout.Add(announce, 0, wx.ALL, 8)
        panel.SetSizer(layout)
        self.CreateStatusBar()
        self.SetStatusText("Activate a screen reader, enter text, then choose Speak.")
        self.Centre()

    def on_speak(self, event):
        try:
            posted = self.region.speak(
                self.message.GetValue(), self.priority.GetStringSelection()
            )
            status = "Notification posted." if posted else "Please enter a message."
            if posted and not self.region.supports_priority:
                status += " This ATK version does not support priorities."
            self.SetStatusText(status)
        except LiveRegionError as error:
            wx.MessageBox(str(error), "Announcement unavailable", wx.OK | wx.ICON_ERROR, self)


if __name__ == "__main__":
    app = wx.App()
    frame = LiveRegionDemo()
    frame.Show()
    app.MainLoop()
