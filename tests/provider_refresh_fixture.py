"""Replay a Workbench action against synthetic logins and a temporary cc-switch DB."""
import io
import json
import os
import runpy
import sys
from contextlib import redirect_stdout

from test_cc_switch_provider_adapter import A, AdapterTestCase, ROOT, seed_provider


def replay(agent, current, target=None):
    fixture = AdapterTestCase()
    fixture.setUp()
    try:
        root = str(fixture.dir)
        for key in ("HOME", "USERPROFILE", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "AISC_DATA_ROOT"):
            os.environ[key] = root
        os.environ.pop("OPENAI_API_KEY", None)
        markers = {"claude": fixture.dir / ".credentials.json", "codex": fixture.dir / "auth.json"}
        for engine, path in markers.items():
            path.write_text('{"tokens":{"id_token":"sample"}}')
            for row in ("default", f"{engine}-official"):
                seed_provider(fixture.dir, row, {}, agent=engine, website_url="",
                              is_current=row == (current if engine == agent else "default"),
                              settings={"auth": {}, "config": ""} if engine == "codex" else None)
        if current == "legacy":
            for pid in ("healthy", "legacy"):
                settings = {"env": {"ANTHROPIC_BASE_URL": f"https://{pid}.invalid",
                                    "ANTHROPIC_AUTH_TOKEN": "fixture-" + pid}}
                if agent == "codex":
                    config = f'[model_providers.{pid}]\nbase_url = "https://{pid}.invalid"\n'
                    if pid == "healthy":
                        config += 'api_key = "fixture-healthy"\n'
                    settings = {"auth": {"OPENAI_API_KEY": "fixture-copied"}, "config": config}
                elif pid == "legacy":
                    settings["env"]["ANTHROPIC_API_KEY"] = "fixture-copied"
                seed_provider(fixture.dir, pid, {}, agent=agent, settings=settings, is_current=pid == current)
        args = ["switch", "--id", target] if target else ["list"]
        with redirect_stdout(io.StringIO()) as out:
            code = A.main([*args, "--agent", agent])
        if code:
            raise RuntimeError(out.getvalue())
        inspect = runpy.run_path(str(ROOT / "container" / "aisc-provider-inspect"))["inspect"]
        ctx = {"cc_switch_config_dir": root, "claude_config_dir": root, "codex_config_dir": root}
        return {
            "providers": json.loads(out.getvalue())["providers"],
            "status": inspect(agent, ctx),
            "markers": {engine: path.exists() for engine, path in markers.items()},
        }
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    print(json.dumps(replay(*sys.argv[1:])))
