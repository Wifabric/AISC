"""Exercise registered versions and the real NSIS dispatch branch without touching Windows installations."""
import os
import re
from pathlib import Path
import subprocess

import pytest

from aisc.application.upgrade_registration import PRODUCT, UNINSTALL, Registration


class EarlierPreviewRefused(AssertionError):
    """Only the two known confirmed Preview transitions may fail this way."""


known_refusal = pytest.mark.xfail(strict=True, raises=EarlierPreviewRefused, reason="U-110: manual guidance")


class Registry(dict):
    def read(self, key, name):
        return self.get((key, name))

    def exists(self, key):
        return any(k == key for k, _ in self)

    def write(self, key, name, value):
        self[key, name] = value


@pytest.mark.skipif(os.name != "nt", reason="Windows NSIS")
@pytest.mark.parametrize("target,installed,allowed", [
    pytest.param("2.2.3-preview.2", "2.2.3-preview.1", True, marks=known_refusal),
    pytest.param("2.2.3", "2.2.3-preview.1", True, marks=known_refusal),
    ("2.2.3-preview.2", "2.2.3-preview.2", True),
    ("2.2.3-preview.2", "2.2.3-preview.3", False),
    ("2.2.3-preview.2", "2.2.2-preview.1", False),
    ("2.2.3-preview.2", "2.2.3-preview.1.extra", False),
    ("2.2.3-preview.2", "2.2.3-internal.1", False),
])
def test_interactive_dispatch(tmp_path, target, installed, allowed):
    compiler = Path(os.environ["LOCALAPPDATA"]) / "tauri/NSIS/makensis.exe"
    if not compiler.exists():
        pytest.skip("Tauri NSIS unavailable")
    registry = Registry()
    for name in ("uninstall.exe", "uninstall-ui.exe"):
        (tmp_path / name).touch()
    registration = Registration(registry, installed, "skip", 0)
    registration.snapshot(tmp_path, tmp_path)
    registration.publish()
    version = registry[UNINSTALL, "DisplayVersion"][0]
    assert version == registry[PRODUCT, "InstalledVersion"][0] == installed
    assert registry[PRODUCT, "InteractiveUninstaller"][0] == 1

    # Adapt only registry reads and the confirmation answer. File/path decisions
    # and control flow come from the template. Never copy or execute a worker.
    for name in ("workbench.exe", "aisc.exe", "uninstall.exe", "uninstall-ui.exe"):
        (tmp_path / name).touch()
    template = Path("workbench/src-tauri/nsis/installer.nsi").read_text(encoding="utf8")
    detect = template.split("  machine_done:\n", 1)[1].split("FunctionEnd", 1)[0]
    detect = detect.split("  ; Only ERROR_FILE_NOT_FOUND", 1)[0] + "  ${If} $DetectedDir == \"\"\n" + (
        detect.split('  ${If} $DetectedDir == ""\n', 1)[1])
    leave = template.split("Function LeaveInstalled\n", 1)[1].split("FunctionEnd", 1)[0]
    leave = leave.replace('"$(CONFIRM_UNINSTALL)" IDYES confirmed', '"fixture" /SD ID${ANSWER} IDYES confirmed')
    dispatch = template.split("Function UninstallDetected\n", 1)[1].split("  legacy:", 1)[0]
    checks = template.split("  prepare:\n", 1)[1].split("    ; Run the copy synchronously.", 1)[0]
    assert "ExecWait" not in checks and "ExecWait" not in dispatch
    script = """
Unicode True
RequestExecutionLevel user
SilentInstall silent
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!define BUNDLEID "aisc.test.dispatch"
!define MAINBINARYNAME "workbench"
Var DetectedVersion
Var DetectedDir
Var InstallState
Function RefuseInstall
    SetErrorLevel 48
    Quit
FunctionEnd
Function DetectInstallation
    StrCpy $InstallState "conflict"
""" + detect + """
FunctionEnd
Function LeaveInstalled
""" + leave + """
FunctionEnd
Function UninstallDetected
""" + dispatch + """
  prepare:
""" + checks + r"""
    StrCmp $1 "$DetectedDir\uninstall-ui.exe" 0 manual
    SetErrorLevel 0
    Quit
  legacy:
  manual:
    SetErrorLevel 49
    Quit
FunctionEnd
Section
  SetErrorLevel 47
  Call DetectInstallation
  StrCmp $InstallState "installed" 0 invalid
  Call LeaveInstalled
  invalid:
    Call RefuseInstall
SectionEnd
"""

    def read(match):
        register, key, name = match.groups()
        data, _ = registry[{"MANUPRODUCTKEY": PRODUCT, "UNINSTKEY": UNINSTALL}[key], name]
        value = str(data).replace("$", "$$").replace('"', '$\\"')
        return f"ClearErrors\n  StrCpy {register} \"{value}\""

    script = re.sub(r'ReadReg(?:Str|DWORD) (\$\w+) SHCTX "\$\{(\w+)\}" "([^"]*)"', read, script)
    assert "ReadReg" not in script and "ExecWait" not in script
    source = tmp_path / "dispatch.nsi"
    for answer in ("NO", "YES"):
        source.write_text(f'!define VERSION "{target}"\n!define ANSWER {answer}\nOutFile dispatch.exe\n'
                          + script, encoding="utf8")
        subprocess.run([compiler, "/V2", source], cwd=tmp_path, check=True, timeout=15)
        code = subprocess.run([tmp_path / "dispatch.exe"], timeout=15).returncode
        if answer == "NO":
            assert code == 47
    if allowed and installed != target and code == 49:
        raise EarlierPreviewRefused(f"{installed} to {target} directed to manual uninstall")
    assert code == (0 if allowed else 49)
