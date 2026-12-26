"""Resolve AISC plan phases without renumbering historical records."""
import argparse
from pathlib import Path
import re

MARKER = "<!-- version-cycle:phases=1-5 -->"
CURRENT = ("opening", "batch", "preview", "final", "archive")
LEGACY = ("opening", "planning", "batch", "preview", "final", "archive")


def plan_phase(index):
    lines = index.splitlines()
    statuses = [i for i, line in enumerate(lines) if line.lstrip().startswith("**状态：")]
    if len(statuses) != 1:
        raise ValueError("expected one plan status")
    pos = statuses[0]
    markers = [i for i, line in enumerate(lines) if re.search(r"version-cycle\s*:\s*phases", line, re.I)]
    phases = LEGACY
    if markers:
        if markers != [pos - 1] or lines[pos - 1] != MARKER:
            raise ValueError("invalid or misplaced plan phase marker")
        phases = CURRENT
    match = re.fullmatch(r"\*\*状态：阶段 ([1-6])(?:[ （·].*)?\*\*", lines[pos].rstrip())
    if not match or int(match[1]) > len(phases):
        raise ValueError("invalid plan phase")
    return phases[int(match[1]) - 1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("readme", type=Path)
    parser.add_argument("--expect", choices=CURRENT)
    args = parser.parse_args()
    try:
        phase = plan_phase(args.readme.read_text(encoding="utf8"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.expect and phase != args.expect:
        parser.error(f"expected {args.expect}, found {phase}")
