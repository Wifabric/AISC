"""Stage a verified local Windows archive for isolated development only."""
import argparse
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "packaging/windows/host-proxy.json"


def check(path: Path, expected: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise SystemExit(f"SHA256 mismatch: {path.name}")


def stage(archive: Path, output: Path) -> None:
    spec = json.loads(MANIFEST.read_bytes())
    check(archive, spec["archiveSha256"])
    downloads = ROOT / "container/downloads"
    snapshot = downloads / f"geodata-{spec['geoVersion']}.sha256"
    geo = {name: digest for digest, name in map(str.split, snapshot.read_text().splitlines())}
    if geo.keys() != {"country.mmdb", "geoip.metadb", "geosite.dat"}:
        raise SystemExit("Unexpected Geo snapshot")
    # No merging with an existing bundle or placement under NSIS inputs.
    nsis = ROOT / "workbench/src-tauri/nsis"
    if (output.exists() or output.resolve().is_relative_to(nsis.resolve())
            or output.resolve().is_relative_to((nsis / "bundle").resolve())):
        raise SystemExit("Use a fresh, isolated development directory")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        bundle = Path(tmp) / "aisc-bundle"
        resources = bundle / "host-proxy"
        resources.mkdir(parents=True)
        executable = resources / "mihomo.exe"
        with zipfile.ZipFile(archive) as source:
            with source.open("mihomo-windows-amd64-v1.exe") as src, executable.open("xb") as dst:
                shutil.copyfileobj(src, dst)
        check(executable, spec["executableSha256"])
        for name, digest in geo.items():
            shutil.copyfile(downloads / name, resources / name)
            check(resources / name, digest)
        shutil.copyfile(MANIFEST, resources / "manifest.json")
        output.mkdir()
        bundle.rename(output / bundle.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.archive, args.output)
