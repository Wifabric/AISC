"""Read-only inventory of AISC docs, release lanes and repository Markdown links."""
import json
import posixpath
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
STANDARD = {"ARCHITECTURE.md", "DEVLOG.md", "TODO.md"}
SECTIONS = {"agents", "adr", "workflows", "archive", "plans", "releases"}
EXTERNAL = ("vendor/", "container/_bundle/", "container/cc-switch-skills/",
            ".aisc/", ".aisc-personal/", "secrets/", ".tools/")
PLAN = re.compile(r"docs/plans/(\d+\.\d+\.\d+)-dev-plans/README\.md")


def inventory(root):
    # Git gives the canonical case even on Windows. Only include untracked docs,
    # not transient packaging trees or unrelated local files.
    def names(*options):
        out = subprocess.check_output(["git", "ls-files", "-z", *options], cwd=root)
        return set(out.decode("utf8").split("\0")) - {""}

    files = names() | names("--others", "--exclude-standard", "--", "docs/")
    return {f for f in files if (root / f).is_file()}


def structure(files, index, cli, desktop):
    errors = []
    required = {"docs/" + name for name in STANDARD}
    required.update({"docs/plans/README.md", "docs/archive/README.md"})
    notes = {f"docs/releases/v{v}.md" for v in (cli, desktop)}
    required.update(notes)
    for path in sorted(required - files):
        errors.append(f"missing {path}")

    active = [m[1] for f in files if (m := PLAN.fullmatch(f))]
    if len(active) > 1:
        errors.append("multiple active plans: " + ", ".join(sorted(active)))
    for v in active:
        if any(f.startswith(f"docs/archive/{v}-dev-plans/") for f in files):
            errors.append(f"duplicate active and archived plan {v}")

    # An exception is one named topical file, never a whole retired plan.
    allowed = set(re.findall(
        r"(?m)^<!-- keep-plan: ([\w.-]+\.md) \| \S.*? -->$", index))
    candidates = set(re.findall(
        r"(?m)^<!-- keep-release: (v[0-9][\w.-]+\.md) \| \S.*? -->$", index))
    for name in candidates:
        if not active or "docs/releases/" + name not in files:
            errors.append(f"stale release exception: {name}")
    for name in allowed:
        if "docs/plans/" + name not in files:
            errors.append(f"stale exception: {name}")
    for f in sorted(files):
        if not f.startswith("docs/"):
            continue
        path = f[5:]
        section, _, tail = path.partition("/")
        if not tail:
            if section not in STANDARD:
                errors.append(f"unclassified {f}")
        elif section not in SECTIONS:
            errors.append(f"unclassified {f}")
        elif section == "archive":
            if tail.endswith("/DECISION.md") and f.removesuffix("DECISION.md") + "decisions.md" in files:
                errors.append(f"duplicate decision files: {f}")
        elif section == "plans":
            if tail == "README.md" or tail in allowed:
                continue
            if tail.endswith("/decisions.md"):
                errors.append(f"legacy decisions outside archive: {f}")
            if not any(tail.startswith(v + "-dev-plans/") for v in active):
                errors.append(f"orphan plan: {f}")
        elif section == "releases":
            if "docs/archive/releases/" + tail in files:
                errors.append(f"duplicate release note: {f}")
            if f not in notes and tail not in candidates and not any(re.fullmatch(
                    rf"v{re.escape(v)}(?:-preview\.[1-9]\d*)?\.md", tail) for v in active):
                errors.append(f"archive obsolete note: {f}")
        elif section in {"agents", "workflows", "adr"}:
            if not tail.endswith(".md") or "/" in tail or tail in STANDARD:
                errors.append(f"unclassified or duplicate entry: {f}")
    return errors


def markdown(text):
    """Yield prose lines, excluding fenced examples and inline code."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
        elif match := re.match(r" {0,3}(```+|~~~+)", line):
            fence = match[1]
        else:
            yield number, re.sub(r"(`+)(.+?)\1", r"\2" if line.startswith("#") else "", line)


def anchors(lines):
    ids = set()
    for _, line in lines:
        ids.update(re.findall(r"""<(?:a|span|h\d)\b[^>]*?(?:id|name)=["']([^"']+)""", line, re.I))
        if re.match(r"^#{1,6} ", line):
            label = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", line.strip("# "))
            base = re.sub(r"[^\w -]", "", label.lower()).replace(" ", "-")
            slug = base
            i = 0
            while slug in ids:
                i += 1
                slug = f"{base}-{i}"
            ids.add(slug)
    return ids


def links(files, texts):
    paths = files | {str(p) for f in files for p in PurePosixPath(f).parents}
    lines = {f: list(markdown(text)) for f, text in texts.items()}
    ids = {f: anchors(rows) for f, rows in lines.items()}
    errors = []
    count = fragments = 0
    for f, rows in lines.items():
        for n, line in rows:
            for m in re.finditer(r'(?:\]\(\s*|^\s*\[[^]]+\]:\s*)(<[^>]*>|(?:[^()\s]|\([^()]*\))+)', line):
                raw = m[1].strip("<>")
                if re.match(r"^(?:[a-z][\w+.-]*:|//)", raw, re.I):
                    continue
                parsed = urlsplit(raw)
                path = unquote(parsed.path)
                target = posixpath.normpath(posixpath.join(posixpath.dirname(f), path)) if path else f
                fragment = unquote(parsed.fragment)
                count += 1
                if target not in paths:
                    errors.append(f"{f}:{n} missing path or case mismatch: {raw}")
                elif fragment and target in ids:
                    fragments += 1
                    if fragment not in ids[target] and not re.fullmatch(r"L\d+(-L\d+)?", fragment):
                        errors.append(f"{f}:{n} missing anchor: {raw}")
    return errors, count, fragments


def audit(root):
    files = inventory(root)
    texts = {f: (root / f).read_text(encoding="utf-8-sig") for f in sorted(files)
             if f.endswith(".md") and not f.startswith(EXTERNAL) and not (root / f).is_symlink()}
    cli = (root / "src/aisc/VERSION").read_text().strip()
    desktop = json.loads((root / "workbench/src-tauri/tauri.conf.json").read_text(encoding="utf8"))["version"]
    errors = structure(files, texts.get("docs/plans/README.md", ""), cli, desktop)
    for path in sorted((root / "docs").rglob("*")):
        if path.is_symlink():
            errors.append(f"unexpected symlink: {path.relative_to(root).as_posix()}")
        elif path.is_dir() and not any(path.iterdir()):
            errors.append(f"empty directory: {path.relative_to(root).as_posix()}")
    broken, count, fragments = links(files, texts)
    print(f"docs: {len(texts)} Markdown, {count} local links, {fragments} fragments")
    return errors + broken


if __name__ == "__main__":
    issues = audit(ROOT)
    for issue in issues:
        print(issue)
    raise SystemExit(bool(issues))
