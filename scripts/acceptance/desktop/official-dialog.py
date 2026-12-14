"""Respond only to a two-button confirmation owned by our isolated process."""
import ctypes as c
from ctypes import wintypes as w
import sys
import time

user = c.WinDLL("user32", use_last_error=True)
pid = int(sys.argv[1])
choice = sys.argv[2]
assert choice in ("yes", "no")
callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
clicked = []


def text(hwnd, read):
    buf = c.create_unicode_buffer(256)
    read(hwnd, buf, len(buf))
    return buf.value


@callback
def visit(hwnd, _):
    owner = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(owner))
    if owner.value != pid or not user.IsWindowVisible(hwnd) or text(hwnd, user.GetClassNameW) != "#32770":
        return True
    buttons = []

    @callback
    def child(control, _):
        if text(control, user.GetClassNameW) == "Button" and user.IsWindowVisible(control):
            buttons.append(text(control, user.GetWindowTextW).replace("&", ""))
        return True

    user.EnumChildWindows(hwnd, child, 0)
    if (len(buttons) == 2 and set(buttons).intersection({"确定", "OK", "Yes", "是"})
            and set(buttons).intersection({"取消", "Cancel", "No", "否"})):
        user.PostMessageW(hwnd, 0x466, 1 if choice == "yes" else 2, 0)
        clicked.append(hwnd)
        return False
    return True


for _ in range(60):
    user.EnumWindows(visit, 0)
    if clicked:
        break
    time.sleep(0.15)
else:
    raise SystemExit("Missing confirmation dialog")
for _ in range(30):
    if not user.IsWindowVisible(clicked[0]):
        break
    time.sleep(0.1)
else:
    raise SystemExit("Dialog remained open")
