"""Current-user AISC registration inside the verified payload transaction."""
from pathlib import Path
import re

PRODUCT = r"Software\aisc\AISC Workbench"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AISC Workbench"
SZ, EXPAND_SZ, DWORD = 1, 2, 4


class UserRegistry:
    """Use the same native HKCU view and unexpanded values as the installer."""

    def exists(self, key):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key):
                return True
        except FileNotFoundError:
            return False

    def remove_empty(self, key):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            if winreg.QueryInfoKey(handle)[:2] == (0, 0):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)

    def read(self, key, name):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                return winreg.QueryValueEx(handle, name)
        except FileNotFoundError:
            return None

    def write(self, key, name, value):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
            if value is None:
                winreg.DeleteValue(handle, name)
            else:
                data, kind = value
                winreg.SetValueEx(handle, name, 0, kind, data)


def _normalize(path):
    return path.strip(" ").strip('"').rstrip("\\").lower()


class Registration:
    """NSIS decides conflict prompts. Never accept a registry path or raw PATH from argv."""

    def __init__(self, registry, version, action, size):
        if action not in {"skip", "existing", "append", "prepend", "remove"} or not re.fullmatch(
                r"\d+\.\d+\.\d+([-+][0-9a-zA-Z.+-]+)?", version):
            raise ValueError("invalid installer metadata")
        self.registry = registry
        self.version = version
        self.action = action
        self.size = int(size)
        self.baseline = {}
        self.changes = {}
        self.applied = []
        self.new_keys = set()
        self.step = "registration"

    def _read(self, key, name):
        if (key, name) not in self.baseline:
            self.baseline[key, name] = self.registry.read(key, name)
        return self.baseline[key, name]

    def _set(self, key, name, data, kind=SZ):
        previous = self._read(key, name)
        value = None if data is None else (data, kind)
        if previous != value:
            self.changes[key, name] = (previous, value)

    def _plan_path(self, directory):
        if self.action == "skip":
            return
        path, kind = self._read("Environment", "Path") or ("", EXPAND_SZ)
        if kind not in (SZ, EXPAND_SZ):
            raise ValueError("unsupported PATH type")
        owned = self._read(PRODUCT, "PathEntryOwned") == (1, DWORD)
        old = self._read(PRODUCT, "PathEntry") if owned else None
        entries = path.split(";") if path else []
        wanted = _normalize(directory)
        moved = owned and (not old or _normalize(old[0]) != wanted)
        if moved and old and old[0]:
            entries = [e for e in entries if _normalize(e) != _normalize(old[0])]
        if self.action == "remove":
            if not moved:
                raise ValueError("owned PATH entry changed after probe")
            self._set(PRODUCT, "PathEntryOwned", None)
            self._set(PRODUCT, "PathEntry", None)
            self._set("Environment", "Path", ";".join(entries), EXPAND_SZ)
            return
        if not any(_normalize(e) == wanted for e in entries):
            if self.action == "existing":
                raise ValueError("PATH changed after probe")
            entries.insert(0 if self.action == "prepend" else len(entries), directory)
            owned = True
        elif moved:
            owned = False
            self._set(PRODUCT, "PathEntryOwned", None)
            self._set(PRODUCT, "PathEntry", None)
        self._set("Environment", "Path", ";".join(entries), EXPAND_SZ)
        if owned:
            self._set(PRODUCT, "PathEntryOwned", 1, DWORD)
            self._set(PRODUCT, "PathEntry", directory)

    def snapshot(self, stage: Path, target: Path):
        self._set(PRODUCT, "", str(target))
        self._set(PRODUCT, "InstallerSource", "nsis")
        self._set(PRODUCT, "InstalledVersion", self.version)
        self._set(PRODUCT, "InteractiveUninstaller", 1, DWORD)
        self._set(PRODUCT, "FirstRun", 1, DWORD)
        self._set(PRODUCT, "DockerHint", "installer_checked")
        self.step = "path"
        self._plan_path(str(target))
        self.step = "registration"
        self._set(UNINSTALL, "MainBinaryName", "workbench.exe")
        self._set(UNINSTALL, "DisplayName", "AISC Workbench")
        self._set(UNINSTALL, "DisplayIcon", f'"{target / "workbench.exe"}"')
        self._set(UNINSTALL, "DisplayVersion", self.version)
        self._set(UNINSTALL, "Publisher", "aisc")
        self._set(UNINSTALL, "InstallLocation", f'"{target}"')
        self._set(UNINSTALL, "UninstallString", f'"{target / "uninstall.exe"}"')
        self._set(UNINSTALL, "NoModify", 1, DWORD)
        self._set(UNINSTALL, "NoRepair", 1, DWORD)
        uninstall_size = sum((stage / name).stat().st_size
                             for name in ("uninstall.exe", "uninstall-ui.exe"))
        self._set(UNINSTALL, "EstimatedSize", self.size + uninstall_size // 1024, DWORD)

    def _check(self, key, expected):
        self.step = "path" if key[0] == "Environment" else "registration"
        if self.registry.read(*key) != expected:
            raise ValueError("registration changed during installation")

    def publish(self):
        for key, value in self.baseline.items():
            self._check(key, value)
        for key, (previous, value) in self.changes.items():
            self._check(key, previous)
            if not self.registry.exists(key[0]):
                self.new_keys.add(key[0])
            # A failed write may still have created a key or changed its value.
            self.applied.append(key)
            self.registry.write(*key, value)
            self._check(key, value)

    def rollback(self):
        blocked = set()
        for key in reversed(self.applied):
            step = "path" if key[0] == "Environment" else "registration"
            previous, value = self.changes[key]
            try:
                current = self.registry.read(*key)
                if current == previous:
                    continue
                if current != value:
                    blocked.add(step)
                    continue
                self.registry.write(*key, previous)
                if self.registry.read(*key) != previous:
                    blocked.add(step)
            except OSError:
                blocked.add(step)
        # Even an empty uninstall key blocks a subsequent fresh install.
        for key in self.new_keys:
            step = "path" if key == "Environment" else "registration"
            try:
                if self.registry.exists(key):
                    self.registry.remove_empty(key)
                    if self.registry.exists(key):
                        blocked.add(step)
            except OSError:
                blocked.add(step)
        return blocked
