"""Validate a scoped human decision. This does not authenticate the author."""
import re


def decision_file(plan):
    current = plan / "DECISION.md"
    legacy = plan / "decisions.md"
    if current.exists() and legacy.exists():
        raise ValueError("ambiguous decision files")
    if legacy.exists() and plan.resolve().parent.parts[-2:] != ("docs", "archive"):
        raise ValueError("legacy decision file outside archive")
    return legacy if legacy.exists() else current


def require_decision(plan, ref, kind, version, scope=None):
    if kind not in ("batch", "publish", "upgrade", "accept", "close", "waive", "guest", "p01", "p02", "downgrade"):
        raise ValueError("unknown decision type")
    if kind in ("p01", "p02"):
        guid = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
        if not re.fullmatch(r"\d+\.\d+\.\d+-internal\.[1-9]\d*", version) or not re.fullmatch(
                rf"{kind.upper()}:{guid}:{guid}:install[0-9]+-[0-9]{{14}}(?::[a-f0-9]{{64}}){{4}}:[a-f0-9]{{40}}(?::[a-f0-9]{{64}}){{2}}", scope or ""):
            raise ValueError(f"invalid {kind.upper()} binding")
    elif kind == "guest":
        if not re.fullmatch(r"\d+\.\d+\.\d+-internal\.[1-9]\d*", version) or not re.fullmatch(
                r"(Fresh|ImageRetry|LowSpace):[A-Z]:/AISC Workbench", scope or ""):
            raise ValueError("invalid internal guest scenario or target")
    elif not re.fullmatch(r"\d+\.\d+\.\d+(-preview\.[1-9]\d*)?", version):
        raise ValueError("invalid full version")
    if not scope or not scope.strip():
        raise ValueError("explicit scope required")
    if kind == "waive" and ("-preview." not in version or not re.fullmatch(
            r"[0-9a-f]{64}:(fresh|upgrade|automation|desktop|recovery):(FAIL|NOT RUN)", scope)):
        raise ValueError("invalid single-item preview waiver")
    if kind == "accept" and not re.fullmatch("[0-9a-f]{64}", scope):
        raise ValueError("invalid artifact digest")
    if kind == "downgrade" and ("-preview." not in version or not re.fullmatch(
            "[0-9a-f]{64}:(?:[0-9a-f]{64}|no-pair)", scope)):
        raise ValueError("invalid Preview downgrade binding")
    if not re.fullmatch(r"D-[1-9]\d*", ref or ""):
        raise ValueError("invalid decision ID")
    text = decision_file(plan).read_text(encoding="utf8")
    sections = re.split(r"(?m)(?=^#{1,6} )", text)
    found = [s for s in sections if re.match(r"^#+ " + ref + r"\b", s)]
    if len(found) != 1:
        raise ValueError("missing or duplicate decision reference")
    rows = [line.split("|") for line in found[0].splitlines() if line.startswith("decision|")]
    if len(rows) != 1 or len(rows[0]) != 7:
        raise ValueError("one structured decision required")
    fields = rows[0]
    if (fields[:5] != ["decision", ref, kind, version, "主开发"]
            or not fields[5].strip() or not fields[6].strip()
            or (scope is not None and fields[5] != scope)
            or "「" + fields[6] + "」" not in found[0]):
        raise ValueError("decision type, version, scope or original reply mismatch")
    return fields[5]

if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    for name in ("ref", "kind", "version", "scope"):
        parser.add_argument(name)
    try:
        require_decision(**vars(parser.parse_args()))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"STOP {exc}")
    print("OK decision record. Check actual maintainer authorization separately.")
