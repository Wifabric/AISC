"""Codex relay credentials live only in the runtime container's private tmpfs."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from pathlib import Path


RUNTIME_ROOT = Path("/dev/shm")


def runtime(native: Path) -> Path:
    # Each workspace already has its own container. Separate temporary and
    # project scopes too. Docker discards /dev/shm even on an unclean stop.
    suffix = hashlib.sha256(str(native.resolve()).encode()).hexdigest()[:24]
    path = RUNTIME_ROOT / ("aisc-codex-" + suffix)
    path.mkdir(mode=0o700, exist_ok=True)
    if (path.is_symlink() or path.resolve() == native.resolve()
            or (os.name == "posix" and (path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077))):
        raise ValueError("Invalid Codex relay directory")
    return path


@contextmanager
def proxy_environment(env, enabled=True):
    """Give cc-switch a separate auth.json, retaining its live TOML updates.

    cc-switch replaces config.toml atomically. A symlink alone would leave
    later adapter reads and the engine pinned to an obsolete profile.
    """
    base = env.get("CODEX_CONFIG_DIR") or env.get("CODEX_HOME")
    if not base or not enabled:
        yield env
        return
    import fcntl
    native = Path(base).resolve()
    private = runtime(native)
    with (private / "sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        config = native / "config.toml"
        live = private / "config.toml"
        if not live.is_symlink():
            live.unlink(missing_ok=True)
            live.symlink_to(config)
        if live.resolve() != config.resolve() or (private / "auth.json").is_symlink():
            raise ValueError("Invalid Codex relay link")
        scope = {**env, "CODEX_HOME": str(private), "CODEX_CONFIG_DIR": str(private),
                 "AISC_CODEX_PROXY": "1"}
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CODEX_ACCESS_TOKEN"):
            scope.pop(key, None)
        yield scope
        if live.is_file() and not live.is_symlink():
            content = live.read_text(encoding="utf-8")
            # Failover activation can regenerate the profile without the
            # workspace's terminal preferences. Keep those outside the row.
            if config.is_file():
                from default_mcp import _toml_value
                original = tomllib.loads(config.read_text(encoding="utf-8"))
                current = tomllib.loads(content)
                for section in ("tui", "history", "notice"):
                    if isinstance(original.get(section), dict) and section not in current:
                        content += f"\n[{section}]\n" + "".join(
                            f"{json.dumps(k)} = {_toml_value(v)}\n" for k, v in original[section].items())
            with tempfile.NamedTemporaryFile(dir=native, delete=False) as file:
                file.write(content.encode("utf-8"))
            try:
                os.replace(file.name, config)
            finally:
                Path(file.name).unlink(missing_ok=True)
            live.unlink()
            live.symlink_to(config)


def engine(native: Path, relay_key: str | None = None) -> Path:
    """Select the native or third-party view after cc-switch loads the profile."""
    native = native.resolve()
    config = native / "config.toml"
    try:
        if not config.is_file() and not relay_key:
            return native
        with config.open("rb") as file:
            profile = tomllib.load(file)
        if profile.get("profile"):
            profile.update(profile["profiles"][profile["profile"]])
        provider = profile.get("model_provider", "openai")
        selected = profile.get("model_providers", {}).get(provider, {})
        if relay_key and (
            profile.get("openai_base_url") or profile.get("base_url")
            or selected.get("base_url") != "http://127.0.0.1:15702/v1"
            or selected.get("experimental_bearer_token") != "PROXY_MANAGED"
            or selected.get("api_key", relay_key) not in (relay_key, "PROXY_MANAGED")
            or any(selected.get(k) for k in (
                "env_key", "http_headers", "env_http_headers", "auth"))
        ):
            raise ValueError("Invalid relay")
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        raise SystemExit("Could not verify Codex relay configuration. Re-select the provider and retry.") from None
    if not (profile.get("openai_base_url") or selected.get("base_url")):
        return native
    private = runtime(native) / "engine"
    private.mkdir(mode=0o700, exist_ok=True)
    if private.is_symlink():
        raise ValueError("Invalid Codex engine directory")
    # Use an allow-list: never link auth, cached accounts or the entire home.
    dirs = ("sessions", "archived_sessions", "skills", "rules", "shell_snapshots", "tmp", "log")
    files = ("config.toml", "AGENTS.md", "history.jsonl", "session_index.jsonl",
             "aisc-model-catalog.json", "cc-switch-model-catalog.json")
    for name in dirs + files:
        target = native / name
        if name in dirs:
            target.mkdir(exist_ok=True)
        try:
            (private / name).symlink_to(target)
        except FileExistsError:
            if (private / name).resolve() != target.resolve():
                raise ValueError("Invalid Codex workspace link")
    # The proxy owns upstream authentication. The engine needs only a local
    # marker, including after a restart before the first provider edit.
    with tempfile.NamedTemporaryFile(dir=private, delete=False) as file:
        file.write(b'{"OPENAI_API_KEY":"AISC_PROXY_PLACEHOLDER"}')
    os.replace(file.name, private / "auth.json")
    return private


if __name__ == "__main__":
    if sys.argv[1:] == ["--engine"]:
        from provider_credentials import verify_launch
        print(engine(Path(os.environ["CODEX_CONFIG_DIR"]), verify_launch("codex")))
        sys.exit(0)
    with proxy_environment(dict(os.environ)) as environment:
        status = subprocess.call(sys.argv[1:], env=environment)
    sys.exit(status)
