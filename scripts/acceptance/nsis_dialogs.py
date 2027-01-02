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


def describe(window, pid, buttons):
    # Never log arbitrary UI text (paths, usernames, command lines).
    title = gui.GetWindowText(window).strip()
    if title not in ("Installer Language", "AISC Workbench", "AISC Workbench Setup",
                     "AISC Workbench Uninstall", "AISC Workbench 安装", "AISC Workbench 卸载"):
        title = "<other>"
    controls = sorted(set(buttons) & {1, 2, 3, 6, 7})
    return f"pid={pid} title={title!r} controls={controls}"


def cancel_installed(command, version, directory):
    remove(command, version, cancel=True, directory=directory)


def remove(setup, version, *, cancel=False, legacy=False, directory=None):
    """Require the observed confirmation and verified removal pages, never blind keystrokes."""
    process = subprocess.Popen(setup if directory is not None else [setup])
    owner = psutil.Process(process.pid)
    deadline = time.monotonic() + 120
    state = "welcome"
    workers = set()
    last = {}

    def failure(reason):
        return RuntimeError(
            f"NSIS did not complete at {state}: {reason}, setup_pid={process.pid} "
            f"workers={sorted(workers)} returncode={process.returncode}, last={last}"
        )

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
                last["worker" if pid in workers else "setup"] = describe(window, pid, buttons)
                if pid == process.pid and state in ("worker", "removing", "removed"):
                    if "Could not verify the uninstaller" in text or "无法核实" in text:
                        raise failure("manual_uninstall")
                    if "Removal was canceled" in text or "卸载已取消" in text:
                        raise failure("removal_incomplete")
                button = None
                if (state == ("worker" if pid in workers else "welcome")
                        and gui.GetWindowText(window) == "Installer Language"
                        and "Please select a language." in labels and 1 in buttons
                        and gui.GetWindowText(buttons[1]) == "OK"
                        and any(gui.GetClassName(h) == "ComboBox" for h in controls)):
                    button = 1  # MUI_UNGETLANGUAGE can also prompt after a silent install.
                elif pid in workers:
                    if state == "worker" and 1 in buttons:
                        boxes = [h for h in controls if gui.GetClassName(h) == "Button"
                                 and gui.GetWindowLong(h, -16) & 15 in (2, 3)]
                        if len(boxes) != 3 or gui.GetWindowText(buttons[1]) not in (
                                "&Uninstall", "Uninstall", "卸载(&U)", "卸载"):
                            raise failure("missing cleanup selection")
                        for box in boxes:
                            if gui.SendMessage(box, 0xF0, 0, 0):  # BM_GETCHECK
                                if not legacy or "docker" not in gui.GetWindowText(box).lower():
                                    raise failure("unsafe cleanup default")
                                gui.SendMessage(box, 0xF1, 0, 0)  # BM_SETCHECK
                                if gui.SendMessage(box, 0xF0, 0, 0):
                                    raise failure("cannot retain legacy Docker resources")
                        button, state = 1, "removing"
                    elif (state == "removing" and 1 in buttons
                          and gui.GetWindowText(buttons[1]) in ("&Close", "Close", "关闭(&L)", "关闭")):
                        button, state = 1, "removed"
                elif state == "welcome" and 1 in buttons and "AISC Workbench" in text:
                    button, state = 1, "installed"
                elif state == "installed" and 1 in buttons and version in text and any(
                        label in labels for label in ("Uninstall AISC Workbench", "卸载 AISC Workbench")):
                    if directory is not None:
                        radios = [h for h in controls if gui.GetClassName(h) == "Button"
                                  and gui.GetWindowLong(h, -16) & 15 in (4, 9)]
                        lines = text.splitlines()
                        if (str(directory) not in lines or not any(line.endswith(" " + version) for line in lines)
                                or len(radios) != 1 or gui.GetWindowText(radios[0]) not in (
                                    "Uninstall AISC Workbench", "卸载 AISC Workbench")
                                or gui.SendMessage(radios[0], 0xF0, 0, 0) != 1):
                            raise failure("missing installed baseline or uninstall-only choice")
                    button, state = 1, "confirm"
                elif state == "confirm" and version in text and 6 in buttons and 7 in buttons:
                    button, state = (7, "cancelled") if cancel else (6, "worker")
                elif state in ("removed", "removing") and (
                        f"AISC Workbench {version} was removed. Run setup again to install." in labels
                        or f"AISC Workbench {version} 已卸载。如需安装，请另行运行安装包。" in labels):
                    # A single MB_OK may expose IDCANCEL (2) instead of IDOK (1).
                    if len(buttons) != 1 or not set(buttons) <= {1, 2}:
                        raise failure("ambiguous verification controls")
                    button = next(iter(buttons))
                    if gui.GetWindowText(buttons[button]) not in ("OK", "确定"):
                        raise failure("unknown verification control")
                    state = "verified"
                if button is not None:
                    gui.PostMessage(buttons[button], 0xF5, 0, 0)  # BM_CLICK
                    break
        if (state != ("cancelled" if cancel else "verified")
                or process.returncode not in ((0, 1) if cancel else (0,))):
            raise failure("timeout" if process.returncode is None else "exit")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
