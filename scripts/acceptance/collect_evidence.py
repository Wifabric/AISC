"""Offline checks against only the installed bundle, never the checkout's container/."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def cases(full):
    for agent in ("codex", "manual"):
        yield f"accept/codex_startup.py::test_startup[{agent}]"
        yield f"accept/codex_startup.py::test_deleted_default_startup[{agent}]"
    for name in ("resync_and_startup_leave_custom_disabled_or_deleted_entries_untouched",
                 "deleted_default_does_not_claim_custom_or_disabled_live_or_backup"):
        yield "tests/test_default_github_mcp.py::DefaultGithubMcpTests::test_" + name
    if full:
        for fault in ("lock", "copy"):
            yield f"accept/codex_startup.py::test_fallback[{fault}]"
    for agent in ("claude", "codex"):
        yield "native/" + agent
    for scenario in ("fresh", "implicit", "single", "empty"):
        yield "cold/" + scenario


def stage(directory):
    # Share only the fixture modules and pure Python pytest dependencies.
    for module in ("pytest", "_pytest", "pluggy", "packaging", "iniconfig", "pygments"):
        source = Path(importlib.util.find_spec(module).origin).parent
        shutil.copytree(source, directory / "site" / module, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(importlib.util.find_spec("py").origin, directory / "site" / "py.py")
    for relative in ("test_default_github_mcp.py", "integration/docker/replay_native_route.py",
                     "integration/docker/native_sse.py"):
        dest = directory / "tests" / relative
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / "tests" / relative, dest)


def cold_case(node, image, cmd, name):
    start = time.monotonic()
    scenario = node.split("/")[1]
    observed = []
    result = {"case": node, "status": "FAIL", "observed": observed}
    subprocess.run(["docker", "volume", "create", name], check=True, capture_output=True, timeout=30)
    try:
        cmd.extend(["-v", f"{name}:/root/app", "-e", "CLI_SCOPE=project"])
        for phase in ("seed", "first", "restart"):
            if phase == "seed" and scenario == "fresh":
                continue
            # Seed only the volume. Both subsequent containers boot the pinned image normally.
            entry = ["--entrypoint", "python3", image] if phase == "seed" else [image, "python3"]
            proc = subprocess.run([*cmd, *entry, "-B", "/qa/accept/cold_boot.py", scenario, phase],
                                  capture_output=True, timeout=150, text=True, encoding="utf-8", errors="replace")
            evidence = [line[9:] for line in proc.stdout.splitlines() if line.startswith("EVIDENCE=")]
            if proc.returncode or (phase != "seed" and len(evidence) != 1):
                result.update(error=phase, exit_code=proc.returncode)
                break
            if phase != "seed":
                observed.append(json.loads(evidence[0]))
        else:
            result["status"] = "PASS"
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
        result["error"] = "timeout: " + phase
    finally:
        subprocess.run(["docker", "volume", "rm", name], check=True, capture_output=True, timeout=30)
    result["seconds"] = round(time.monotonic() - start, 2)
    return result


def _unique_fields(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("duplicate field")
    return data


def _native_record(stdout, prefix):
    lines = [line[len(prefix):] for line in stdout.splitlines() if line.startswith(prefix)]
    if len(lines) == 1:
        try:
            data = json.loads(lines[0], object_pairs_hook=_unique_fields)
            if type(data) is dict:
                return data
        except (ValueError, RecursionError):
            pass
    return None


def _native_status(stdout):
    status = _native_record(stdout, "NATIVE_STATUS=")
    counts = {"count", "completed", "timeouts", "write_errors", "handler_errors"}
    if not status or set(status) != {"42", "43", "http", "active"}:
        return None
    if type(status["active"]) is not int or status["active"] < 0:
        return None
    outstanding = 0
    for marker in ("42", "43", "http"):
        row = status[marker]
        flags = set() if marker == "http" else {"upstream_match", "model_match"}
        if (type(row) is not dict or set(row) != counts | flags
                or any(type(row[k]) is not int or row[k] < 0 for k in counts)
                or any(type(row[k]) is not bool for k in flags)):
            return None
        pending = row["count"] - sum(row[k] for k in counts - {"count"})
        if pending < 0:
            return None
        outstanding += pending
    return status if outstanding <= status["active"] else None


def _native_evidence(agent, stdout, result):
    status = _native_status(stdout)
    if not status:
        return False
    result["native_status"] = status
    if status["active"] or status["http"]["count"] != status["http"]["completed"]:
        return False
    for marker in ("42", "43"):
        row = status[marker]
        if not (row["count"] == row["completed"] == 1 and row["upstream_match"] and row["model_match"]):
            return False
    data = _native_record(stdout, "EVIDENCE=")
    codex = agent == "codex"
    turns = [["42", "A", "model-A"], ["43", "C", "model-X" if codex else "claude-haiku-4-5"]]
    if not data or data.get("cli_turns") != turns:
        return False
    # Only the fixture's known menu labels and HTTP tuples may enter a report.
    observed = dict(cli_turns=turns, menus={"ABC": "model-A", "BAC": "model-B"},
                    selected="model-X (current)" if codex else "model-B ✔",
                    after_reorder="model-X (current)" if codex else "model-A ✔", empty_queue_hits=0)
    if type(data.get("empty_queue_hits")) is not int or any(data.get(k) != v for k, v in observed.items()):
        return False
    default = "gpt-6.2-astra" if codex else "claude-opus-5"
    http = data.get("http")
    if not isinstance(http, list) or not http:
        return False
    chain = [["A", "model-A"], ["B", "model-B"], ["C", default]]
    for item in http:
        if (type(item) is not dict or set(item) != {"requested", "received", "status"}
                or item["requested"] not in (default, "model-A")
                or type(item["status"]) is not int or item["status"] not in (200, 503)
                or item["received"] not in (chain[:1], chain[1:2], chain[2:], chain[:2], chain)
                or (item["status"] == 503 and item["received"] != chain)):
            return False
    # Other CLI probes can add unmarked traffic; every receipt must still
    # have at least one corresponding completion per upstream it reached.
    if sum(len(item["received"]) for item in http) > status["http"]["completed"]:
        return False
    observed["http"] = http
    result["observed"] = observed
    return True


def run_case(node, bundle, image, directory):
    name = "preview-qa-" + uuid.uuid4().hex
    cmd = ["docker", "run", "--rm", "--network", "none", "--pull=never", "--name", name,
           "-e", "PYTHONPATH=/qa/site:/qa/tests",
           "-e", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1"]
    for folder, target in [(bundle / "container", "container"), (bundle / "config", "config"),
                           (HERE, "accept"), (directory / "tests", "tests"), (directory / "site", "site")]:
        cmd.extend(["-v", f"{folder}:/qa/{target}:ro"])
    if node.startswith("cold/"):
        return cold_case(node, image, cmd, name)
    cmd.extend(["--entrypoint", "python3", "-w", "/qa"])
    if node.startswith("native/"):
        agent = node.split("/")[1]
        cmd.extend([image, "-B", "tests/integration/docker/replay_native_route.py", agent])
        success = rf"^native route PASS {agent}$"
    else:
        cmd.extend([image, "-B", "-m", "pytest", "-p", "no:cacheprovider",
                    "--durations=2", "--durations-min=0", "-q", "-s", node])
        success = r"^1 passed(?:, [0-9]+ subtests passed)? in "
    start = time.monotonic()
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=690, text=True, encoding="utf-8", errors="replace")
        passed = proc.returncode == 0 and re.search(success, proc.stdout, re.M)
        result = {"case": node, "status": "PASS" if passed else "FAIL"}
        duration = None if node.startswith("native/") else re.search(r"([0-9.]+)s call\s+", proc.stdout)
        if duration:
            result["call_seconds"] = float(duration[1])
        if node.startswith("native/"):
            passed = _native_evidence(agent, proc.stdout, result) and passed
        else:
            for line in proc.stdout.splitlines():
                if line.startswith("EVIDENCE="):
                    result["observed"] = json.loads(line.split("=", 1)[1])
        if not passed:
            result["status"] = "FAIL"
            result["exit_code"] = proc.returncode
            result["error"] = "missing evidence, missing success marker or nonzero exit"
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
        result = {"case": node, "status": "FAIL", "error": "timeout"}
    result["seconds"] = round(time.monotonic() - start, 2)
    return result


def internal_identity(installer, manifest):
    version = manifest.get("workbench_version", "")
    if not re.fullmatch(r"\d+\.\d+\.\d+-internal\.[1-9]\d*", version):
        return None
    with installer.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if (installer.name != manifest["installer"] or digest != manifest["installer_sha256"]
            or not re.fullmatch("[a-f0-9]{40}", manifest["commit"])):
        raise ValueError("invalid internal installer")
    return {"version": version, "sha256": digest}


def candidate_commit(installer, identity):
    path = installer.parent / "candidate.json"
    if not path.exists():
        return None
    manifest = json.loads(path.read_text(encoding="utf8"))
    internal = internal_identity(installer, manifest)
    if internal and all(identity[k] == v for k, v in internal.items()):
        return manifest["commit"]
    if (not re.fullmatch("[a-f0-9]{40}", manifest["commit"])
            or any(manifest.get(k) != identity[k] for k in ("version", "sha256"))):
        raise ValueError("wrong candidate manifest")
    if manifest.get("tag") != "v" + identity["version"] or manifest.get("conclusion") != "success":
        raise ValueError("candidate release not verified")
    return manifest["commit"]


def installer_info(installer):
    manifest = installer.parent / "candidate.json"
    if manifest.exists():
        internal = internal_identity(installer, json.loads(manifest.read_bytes()))
        if internal:
            return internal
    match = re.fullmatch(r"AISC-Workbench-(\d+\.\d+\.\d+(?:-[\w.-]+)?)-setup\.exe", installer.name)
    if not match:
        raise ValueError("unexpected installer name")
    checksum = Path(f"{installer}.sha256").read_text(encoding="utf-8-sig").strip()
    with installer.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if not re.fullmatch(rf"{digest}\s+\*?{re.escape(installer.name)}", checksum, re.I):
        raise ValueError("installer SHA256 or filename mismatch")
    return {"version": match[1], "sha256": digest}


def output(cmd, **kwargs):
    return subprocess.check_output(cmd, text=True, timeout=120, stderr=subprocess.PIPE, **kwargs).strip()


def failure(exc, stage_name):
    # Commands, local paths and raw subprocess streams may contain credentials.
    reason = type(exc).__name__
    result = {"stage": stage_name, "error": reason}
    if isinstance(exc, subprocess.CalledProcessError):
        result["exit_code"] = exc.returncode
        if any(Path(str(arg)).name == "artifact.py" for arg in exc.cmd):
            result.update(stage="bundle", error="bundle verification failed")
            stale = re.findall(r"npm preset stale or unexpected: ([A-Za-z0-9_.-]+\.tgz)\s*$",
                               str(exc.stdout or ""), re.M)
            if stale:
                result.update(error="stale or unexpected npm preset",
                              files=["container/downloads/" + name for name in stale])
        elif any(Path(str(arg)).name == "verify-install.ps1" for arg in exc.cmd):
            result.update(stage="registration", error="Windows registration check failed")
        else:
            result["error"] = stage_name + " command failed"
    elif type(exc) is ValueError:
        result["error"] = str(exc)
    return result


def verify_install(install, installer, bundle, identity=None):
    info = dict(identity or installer_info(installer))
    windows = json.loads(output(["pwsh", "-NoProfile", "-File", HERE / "verify-install.ps1", install]))
    if windows != {"registry": info["version"], "product": info["version"]}:
        raise ValueError("installer, registry and product versions differ")
    info.update(windows)
    verify = output([sys.executable, "-B", ROOT / "packaging/artifact.py", "verify", "--bundle", bundle])
    if "VERIFICATION: PASSED" not in verify:
        raise ValueError("bundle verification failed")
    with tempfile.TemporaryDirectory() as temp:
        env = {key: os.environ[key] for key in ("SYSTEMROOT", "TEMP", "TMP", "PATH") if key in os.environ}
        for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "AISC_DATA_ROOT"):
            env[key] = temp
        cli = json.loads(output([install / "aisc.exe", "--format", "json", "version"],
                                cwd=temp, env=env))["data"]
    version = (bundle / "VERSION").read_text().strip()
    compatible = json.loads((bundle / "manifest.json").read_text())["compatible_cli_versions"]
    if cli["bundle_version"] != version or cli["cli_version"] not in compatible:
        raise ValueError("CLI and bundle versions incompatible")
    info.update(cli=cli["cli_version"], bundle=version, artifact_verify="PASS")
    return info


def verify_image(bundle, image):
    identity = output(["docker", "image", "inspect", "--format", "{{.Id}}", image])
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", identity):
        raise ValueError("missing local image identity")
    result = json.loads(output(["docker", "run", "--rm", "--network", "none", "--pull=never",
                                "--entrypoint", "python3", "-v", f"{bundle / 'container'}:/qa/container:ro",
                                "-v", f"{bundle / 'config'}:/qa/config:ro", "-v", f"{HERE}:/qa/accept:ro",
                                identity, "-B", "/qa/accept/verify_image.py"]))
    result.update(id=identity, tag=image)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("install", type=Path)
    parser.add_argument("installer", type=Path)
    parser.add_argument("image")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--intervention", choices=["files", "config", "dependency", "none"], default="none")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    report = {"started": datetime.now(timezone.utc).isoformat(), "status": "FAIL",
              "suite": "full" if args.full else "smoke", "checks": []}
    report.update(run_id=uuid.uuid4().hex, intervention=args.intervention)
    phase = "history"
    try:
        if args.intervention != "none" and not args.previous:
            raise ValueError("intervention requires previous report")
        if args.previous:
            raw = args.previous.read_bytes()
            prior = json.loads(raw)
            if prior["suite"] != report["suite"] or prior["status"] not in ("PASS", "FAIL"):
                raise ValueError("invalid previous report")
            report.update(previous_sha256=hashlib.sha256(raw).hexdigest(),
                          first_status=prior.get("first_status", prior["status"]),
                          intervened=prior.get("intervened", False) or args.intervention != "none")
        phase = "install"
        report["installer"] = installer_info(args.installer)
        commit = candidate_commit(args.installer, report["installer"])
        if commit:
            report["commit"] = commit
        if args.previous:
            previous_id = prior.get("installer", prior.get("install", {})).get("sha256")
            if previous_id and previous_id != report["installer"]["sha256"]:
                raise ValueError("different installer in previous report")
        install = args.install.resolve(strict=True)
        bundle = install / "aisc-bundle"
        report["install"] = verify_install(install, args.installer, bundle, report["installer"])
        phase = "image"
        report["image"] = verify_image(bundle, args.image)
        phase = "runtime"
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            stage(directory)
            with ThreadPoolExecutor(3) as pool:
                jobs = [(node, pool.submit(run_case, node, bundle, report["image"]["id"], directory))
                        for node in cases(args.full)]
                for node, job in jobs:
                    try:
                        item = job.result()
                    except Exception as exc:
                        item = {"case": node, "status": "FAIL", **failure(exc, phase)}
                    report["checks"].append(item)
        if report["checks"] and all(item["status"] == "PASS" for item in report["checks"]):
            report["status"] = "PASS"
    except Exception as exc:
        report.update(failure(exc, phase))
    report.setdefault("first_status", report["status"])
    report.setdefault("intervened", args.intervention != "none")
    report["unmodified_pass"] = (report["first_status"] == report["status"] == "PASS"
                                 and not report["intervened"])
    report["not_run"] = sorted(set(cases(True)) - {item["case"] for item in report["checks"]})
    if report["not_run"]:
        report["not_run_reason"] = report.get("error", "not selected by suite")
    report["finished"] = datetime.now(timezone.utc).isoformat()
    print(json.dumps(report, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
