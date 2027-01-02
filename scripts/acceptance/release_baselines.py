"""Freeze the official Windows release inventory independently of migration reports."""
from enum import IntEnum
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import NamedTuple


REPO = "Wifabric/AISC"
VERSION = re.compile(r"((?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2})(?:-(preview|internal)\.([1-9][0-9]*))?")
SHA = re.compile("[0-9a-f]{64}")
FIXED = {
    "2.1.19": "c790ed32e2360964813500382f578952617cd76b7dd4a9344f39427fc82be60d",
    "2.2.2": "2bfaff5e5f06076a1f72bbb30294fd490d29d95ddde7f519e7d85fe068cf45ca",
}


def asset(version):
    return f"AISC-Workbench-{version}-setup.exe"


def catalog(pages):
    if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
        raise ValueError("missing release inventory")
    versions = {}
    for page in pages:
        for release in page:
            tag = release["tag_name"]
            if type(release["draft"]) is not bool:
                raise ValueError("unknown publication state")
            if release["draft"] or not tag.startswith("v"):
                continue
            version = tag[1:]
            if not VERSION.fullmatch(version) or "-internal." in version:
                continue
            if version in versions:
                raise ValueError("duplicate published version")
            files = [a for a in release["assets"] if a["name"] == asset(version)]
            digest = files[0].get("digest") if len(files) == 1 else None
            versions[version] = digest[7:] if digest and digest.startswith("sha256:") else None
    return versions


class Channel(IntEnum):
    INTERNAL = 0
    PREVIEW = 1
    STABLE = 2


class Version(NamedTuple):
    base: tuple[int, ...]
    channel: Channel
    number: int


def order(version):
    match = VERSION.fullmatch(version)
    if not match:
        raise ValueError("invalid Workbench version")
    base, kind, number = match.groups()
    return Version(tuple(map(int, base.split("."))), Channel[kind.upper()] if kind else Channel.STABLE,
                   int(number or 0))


def select(target, versions):
    if not isinstance(versions, dict) or not versions:
        raise ValueError("empty release inventory")
    key = order(target)
    previous = higher = None
    for version, digest in versions.items():
        other = order(version)
        if other.channel == Channel.INTERNAL or (digest is not None and not SHA.fullmatch(digest)):
            raise ValueError("invalid release identity")
        if other.base == key.base and other.channel == Channel.PREVIEW and other < key:
            if not previous or order(previous) < other:
                previous = version
        if other > key and digest and (not higher or order(higher) > other):
            higher = version
    if key.channel == Channel.PREVIEW and key.number > 1 and not previous:
        raise ValueError("missing previous published preview")
    if previous and not versions[previous]:
        raise ValueError("unverifiable previous preview")
    return previous, higher


class PairUnavailable(ValueError):
    """At least one requested release has no published installer digest."""


def preview_pair(lower, higher, versions):
    """Bind a separate Preview run to two published artifacts, never to a rebuilt package."""
    low, high = order(lower), order(higher)
    if (low.base < (2, 2, 3) or low.channel != Channel.PREVIEW
            or high.channel == Channel.INTERNAL or high <= low):
        raise ValueError("expected a Preview installer and a higher published baseline")
    selected = {v: versions.get(v) for v in (lower, higher)}
    if None in selected.values():
        raise PairUnavailable("missing published installer or SHA256")
    if not all(isinstance(d, str) and SHA.fullmatch(d) for d in selected.values()):
        raise ValueError("unverified Preview pair")
    if selected[lower] == selected[higher]:
        raise ValueError("identical installer digests")
    return selected


if __name__ == "__main__":
    data = subprocess.check_output(["gh", "api", "--paginate", "--slurp",
                                    f"repos/{REPO}/releases?per_page=100"], timeout=120)
    versions = catalog(json.loads(data))
    Path(sys.argv[1]).write_text(json.dumps(versions, sort_keys=True), encoding="utf8")
