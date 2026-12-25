"""Operate only NSIS dialogs owned by this candidate and its copied worker."""
import subprocess
import time

import psutil
import win32gui as gui
import win32process


def visible(parent=None):
    windows = []

    def collect(handle, _):
        if gui.IsWindowVisible(handle):
            windows.append(handle)
        return True

    if parent:
        gui.EnumChildWindows(parent, collect, None)
    else:
        gui.EnumWindows(collect, None)
    return windows


def startup(app, env):
    """A native window is a startup smoke only, independent of desktop signoff."""
    process = subprocess.Popen([app], env=env)
    deadline = time.monotonic() + 45
    try:
        while process.poll() is None and time.monotonic() < deadline:
            if any(win32process.GetWindowThreadProcessId(w)[1] == process.pid
                   and gui.GetClassName(w) != "#32770" and gui.GetWindowText(w) == "AISC Workbench" for w in visible()):
                return
            time.sleep(0.5)
        raise RuntimeError("Workbench did not create its window")
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)


def remove(setup, version, *, cancel=False, legacy=False):
    """Require the observed confirmation and verified removal pages, never blind keystrokes."""
    process = subprocess.Popen([setup])
    owner = psutil.Process(process.pid)
    deadline = time.monotonic() + 120
    state = "welcome"
    try:
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.3)
            if process.poll() is not None:
                break
            workers = set()
            for child in owner.children():
                try:
                    if child.name().lower() == "remove.exe":
                        workers.add(child.pid)
                except psutil.NoSuchProcess:
                    continue
            for window in visible():
                pid = win32process.GetWindowThreadProcessId(window)[1]
                if pid not in workers | {process.pid} or not gui.IsWindowEnabled(window):
                    continue
                controls = visible(window)
                labels = [gui.GetWindowText(h) for h in controls]
                buttons = {gui.GetDlgCtrlID(h): h for h in controls
                           if gui.GetClassName(h) == "Button" and gui.IsWindowEnabled(h)}
                text = "\n".join(labels)
                button = None
                if pid in workers:
                    if state == "worker" and 1 in buttons:
                        boxes = [h for h in controls if gui.GetClassName(h) == "Button"
                                 and gui.GetWindowLong(h, -16) & 15 in (2, 3)]
                        if len(boxes) != 3:
                            raise RuntimeError("missing cleanup selection")
                        for box in boxes:
                            if gui.SendMessage(box, 0xF0, 0, 0):  # BM_GETCHECK
                                if not legacy or "docker" not in gui.GetWindowText(box).lower():
                                    raise RuntimeError("unsafe cleanup default")
                                gui.SendMessage(box, 0xF1, 0, 0)  # BM_SETCHECK
                                if gui.SendMessage(box, 0xF0, 0, 0):
                                    raise RuntimeError("cannot retain legacy Docker resources")
                        button, state = 1, "removing"
                    elif state == "removing" and 1 in buttons and gui.GetWindowText(buttons[1]).replace("&", "") in ("Close", "关闭"):
                        button, state = 1, "removed"
                elif state == "welcome" and any(gui.GetClassName(h) == "ComboBox" for h in controls):
                    button = 1  # language picker
                elif state == "welcome" and 1 in buttons and "AISC Workbench" in text:
                    button, state = 1, "installed"
                elif state == "installed" and version in text and any(
                        label in labels for label in ("Uninstall AISC Workbench", "卸载 AISC Workbench")):
                    button, state = 1, "confirm"
                elif state == "confirm" and version in text and 6 in buttons and 7 in buttons:
                    button, state = (7, "cancelled") if cancel else (6, "worker")
                elif state in ("removed", "removing") and version in text and (
                        "was removed." in text or "已卸载。" in text):
                    button, state = 1, "verified"
                if button is not None:
                    gui.PostMessage(buttons[button], 0xF5, 0, 0)  # BM_CLICK
                    break
        if (state != ("cancelled" if cancel else "verified")
                or process.returncode not in ((0, 1) if cancel else (0,))):
            raise RuntimeError(f"NSIS did not complete at {state}")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
