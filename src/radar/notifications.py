"""Best-effort native OS notifications (Windows toast via WinRT, Linux via notify-send)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

_WIN_TOAST_SCRIPT = (
    "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
    "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
    "$t = [System.Security.SecurityElement]::Escape($env:RADAR_NOTIFY_TITLE);"
    "$b = [System.Security.SecurityElement]::Escape($env:RADAR_NOTIFY_BODY);"
    "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument;"
    "$xml.LoadXml(\"<toast><visual><binding template='ToastText02'><text id='1'>$t</text><text id='2'>$b</text></binding></visual></toast>\");"
    "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Radar').Show($toast)"
)


def notify(title: str, message: str) -> bool:
    """Send a non-blocking OS notification. Never raises and stays silent during tests."""
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("RADAR_NOTIFICATIONS") == "0":
        return False
    clean_title = " ".join(title.split())[:80]
    clean_message = " ".join(message.split())[:220]
    if not clean_title or not clean_message:
        return False
    try:
        if sys.platform == "win32":
            env = {**os.environ, "RADAR_NOTIFY_TITLE": clean_title, "RADAR_NOTIFY_BODY": clean_message}
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-NonInteractive", "-Command", _WIN_TOAST_SCRIPT],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            return True
        if sys.platform.startswith("linux"):
            binary = shutil.which("notify-send")
            if not binary:
                return False
            subprocess.Popen(
                [binary, "--app-name=Radar", clean_title, clean_message],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
    except (OSError, ValueError):
        return False
    return False
