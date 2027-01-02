"""Bind a single Windows NSIS candidate to its staged inputs and Actions run."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


TAURI = Path("workbench/src-tauri")
INPUTS = Path(".nsis-inputs.json")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reject_development_resources(resources):
    # D-216 permits isolated checks only. Drop this gate only once redistribution is cleared.
    if any(name.replace("\\", "/").casefold().startswith("aisc-bundle/host-proxy/")
           for name in resources):
        raise SystemExit("Windows host proxy resources are development-only")


def snapshot(args, identity):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if head != args.commit:
        raise SystemExit("checkout differs from Actions commit")
    cli = Path("src/aisc/VERSION").read_text("utf8").strip()
    if (TAURI / "nsis/bundle/aisc-bundle/VERSION").read_text("utf8").strip() != cli:
        raise SystemExit("bundle CLI version mismatch")
    config = json.loads((TAURI / "tauri.conf.json").read_text("utf8"))
    resources = {"aisc.exe": sha256(TAURI / "binaries/aisc-x86_64-pc-windows-msvc.exe")}
    for source, target in config["bundle"]["resources"].items():
        path = TAURI / source
        if path.is_dir():
            for item in path.rglob("*"):
                if item.is_file():
                    resources[(Path(target) / item.relative_to(path)).as_posix()] = sha256(item)
        else:
            resources[target] = sha256(path)
    reject_development_resources(resources)
    return {
        **identity,
        **({"releases": json.loads(args.releases.read_bytes())} if args.releases else {}),
        "workbench_version": args.version or config["version"],
        "cli_version": cli,
        "resources": resources,
    }


def validate(record):
    for field in ("cli_version", "workbench_version"):
        if not record.get(field):
            raise SystemExit(f"missing {field}")
    resources = record.get("resources", {})
    reject_development_resources(resources)
    required = {"aisc.exe", "aisc-bundle/VERSION", "aisc-bundle/manifest.json", "wg-transcode.ps1"}
    if not required.issubset(resources) or not all(
        re.fullmatch("[a-f0-9]{64}", digest) for digest in resources.values()
    ):
        raise SystemExit("missing or invalid resources")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "seal", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    parser.add_argument("--version", help="effective Workbench version for a pushed release tag")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--releases", type=Path, help="independent published Windows installer digests")
    args = parser.parse_args()
    identity = dict(commit=args.commit, run_id=args.run_id, run_attempt=args.run_attempt)
    if args.action == "prepare":
        INPUTS.write_text(json.dumps(snapshot(args, identity), sort_keys=True), encoding="utf8")
        return

    installers = list(args.directory.glob("*-setup.exe"))
    if len(installers) != 1 or not installers[0].stat().st_size:
        raise SystemExit("expected exactly one non-empty installer")
    installer = installers[0]
    manifest = args.directory / "candidate.json"
    expected = {**identity, "installer": installer.name, "installer_sha256": sha256(installer)}
    if args.action == "seal":
        record = json.loads(INPUTS.read_text("utf8"))
        if record != snapshot(args, identity):
            raise SystemExit("candidate inputs changed during build")
        validate(record)
        manifest.write_text(json.dumps({**record, **expected}, indent=2), encoding="utf8")
        print(sha256(manifest))
    else:
        if args.manifest_sha256 is not None and args.manifest_sha256 != sha256(manifest):
            raise SystemExit("manifest digest mismatch")
        record = json.loads(manifest.read_text("utf8"))
        validate(record)
        for key, value in expected.items():
            if record.get(key) != value:
                raise SystemExit(f"{key} mismatch")


if __name__ == "__main__":
    main()
