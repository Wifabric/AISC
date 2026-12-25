"""Run the public migration UI driver without any real desktop or processes."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


@pytest.fixture
def replay(monkeypatch):
    version = "2.2.3-internal.536"
    pages = [
        (10, "AISC Workbench", {1: "Next"}),
        (10, f"AISC Workbench {version}", {1: "Next", 12: "Uninstall AISC Workbench"}),
        (10, f"Continue to uninstall AISC Workbench {version}", {6: "Yes", 7: "No"}),
    ]
    clicks = []
    clock = iter(range(0, 200, 10))

    def page():
        return pages[len(clicks)]

    def children(_, callback, arg):
        for handle in (99, *page()[2]):
            callback(handle, arg)

    def click(handle, msg, *_):
        assert msg == 0xF5
        clicks.append(handle)

    def window_class(h):
        if h == 99:
            return "ComboBox" if page()[1] == "language" else "Static"
        return "Button"

    def title():
        if page()[1] == "language":
            return "Installer Language"
        return "AISC Workbench Setup" if page()[0] == 10 else "AISC Workbench Uninstall"

    gui = SimpleNamespace(
        EnumWindows=lambda callback, arg: callback(100, arg),
        EnumChildWindows=children, IsWindowVisible=lambda _: True, IsWindowEnabled=lambda _: True,
        GetWindowText=lambda h: {100: title(), 99: page()[1], **page()[2]}[h],
        GetClassName=window_class,
        GetWindowLong=lambda h, _: 3 if h in (15, 16, 17) else 0,
        SendMessage=lambda *_: 0,
        GetDlgCtrlID=lambda h: h, PostMessage=click,
    )
    def poll():
        if len(clicks) == len(pages):
            proc.returncode = 0
        return proc.returncode

    worker = SimpleNamespace(name=lambda: "remove.exe", pid=11)
    proc = SimpleNamespace(pid=10, poll=poll, returncode=None, kill=lambda: None, wait=lambda: None)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda _: (0, page()[0])))
    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(Process=lambda _: SimpleNamespace(children=lambda: [worker] if page()[0] == 11 else [])))
    spec = importlib.util.spec_from_file_location(
        "nsis_dialogs", Path(__file__).parents[1] / "scripts/acceptance/nsis_dialogs.py"
    )
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    driver.subprocess = SimpleNamespace(Popen=lambda *_: proc)
    driver.time = SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda _: None)
    return lambda: driver.remove("setup.exe", version), pages, clicks


def test_setup_refusal_is_reported_without_clicking_or_disclosing_paths(replay):
    remove, pages, clicks = replay
    pages.append((10, "Could not verify the uninstaller for 2.2.3 at PRIVATE_PATH", {1: "OK"}))
    with pytest.raises(RuntimeError) as exc:
        remove()
    assert clicks == [1, 1, 6]
    message = str(exc.value)
    assert "manual_uninstall" in message and "PRIVATE_PATH" not in message
    assert "worker" in message and "pid=10" in message and "AISC Workbench Setup" in message


@pytest.mark.parametrize("close,ok_id,ok", [("&Close", 1, "OK"), ("关闭(&L)", 2, "确定")])
def test_language_worker_cleanup_and_verified_message(replay, close, ok_id, ok):
    remove, pages, clicks = replay
    pages.extend([
        (11, "language", {1: "OK", 2: "Cancel", 98: "Please select a language."}),
        (11, "Confirm", {1: "&Uninstall", 15: "Data", 16: "Docker", 17: "Tools"}),
        (11, "Complete", {1: close}),
        (10, "AISC Workbench 2.2.3-internal.536 was removed. Run setup again to install.", {ok_id: ok}),
    ])
    remove()
    assert clicks == [1, 1, 6, 1, 1, 1, ok_id]


def test_unknown_worker_prompt_is_never_accepted(replay):
    remove, pages, clicks = replay
    pages.append((11, "PRIVATE_PATH", {1: "OK"}))
    with pytest.raises(RuntimeError, match=r"workers=\[11\].*pid=11") as exc:
        remove()
    assert "PRIVATE_PATH" not in str(exc.value)
    assert clicks == [1, 1, 6]


def test_refusal_after_worker_exit_retains_worker_observation(replay):
    remove, pages, clicks = replay
    pages.extend([
        (11, "Confirm", {1: "&Uninstall", 15: "Data", 16: "Docker", 17: "Tools"}),
        (10, "Removal was canceled, failed or could not be verified. PRIVATE_PATH", {2: "OK"}),
    ])
    with pytest.raises(RuntimeError, match="removal_incomplete") as exc:
        remove()
    message = str(exc.value)
    assert "pid=11" in message and "controls=[2]" in message and "returncode=" in message
    assert "PRIVATE_PATH" not in message and clicks == [1, 1, 6, 1]
