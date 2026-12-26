"""Workspace provider selection, native queue control and legacy migration."""
import hashlib
import json
import os
import re
import runpy
import sqlite3
import subprocess
import tempfile
import tomllib
from contextlib import closing, contextmanager, nullcontext
from functools import lru_cache
from pathlib import Path


class RouteError(ValueError):
    pass


class LastProviderError(RouteError):
    code = "AISC_ERR_CC_SWITCH_LAST_PROVIDER"


def state_path():
    root = os.environ.get("CC_SWITCH_CONFIG_DIR")
    return Path(root) / "aisc-model-routes.db" if root else None


@contextmanager
def state():
    path = state_path()
    if path is None:
        raise RouteError("Missing provider configuration directory")
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        # entrypoint opens this before cc-switch creates its own database.
        # Record both defaults at once so the second engine still sees a
        # fresh workspace after the first login creates provider rows.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            db.execute("BEGIN IMMEDIATE")
        fresh = db.in_transaction and not path.with_name("cc-switch.db").exists()
        db.execute("CREATE TABLE IF NOT EXISTS mode(agent TEXT PRIMARY KEY, value TEXT NOT NULL)")
        if fresh:
            db.execute("INSERT OR IGNORE INTO mode VALUES('claude','direct'), ('codex','direct')")
        db.execute("""CREATE TABLE IF NOT EXISTS provider_order(agent TEXT, seq INTEGER,
                      pid TEXT, PRIMARY KEY(agent, pid))""")
        # D-20 subitem 5: the direct-mode selection is independent of the
        # routing candidate pools. Save it when leaving direct so
        # switching back restores the same provider instead of the routing
        # head cc-switch was pointed at.
        db.execute("""CREATE TABLE IF NOT EXISTS direct_selection(agent TEXT PRIMARY KEY,
                      pid TEXT NOT NULL)""")
        db.execute("CREATE TABLE IF NOT EXISTS pending_route(agent TEXT PRIMARY KEY)")
        db.execute("""CREATE TABLE IF NOT EXISTS route_failure(
                      agent TEXT PRIMARY KEY, status TEXT, detail TEXT, remaining INTEGER)""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS clear_route_failure AFTER DELETE ON pending_route
                      BEGIN DELETE FROM route_failure WHERE agent=OLD.agent; END""")
        db.commit()
        yield db


def policy(agent):
    with state() as db:
        return _mode_row(db, agent) or "direct"


def pin_direct(agent, before=...):
    with state() as db:
        db.execute("INSERT OR REPLACE INTO mode VALUES(?, 'direct')", (agent,))
        db.execute("DELETE FROM pending_route WHERE agent=?", (agent,))
        _sync_picker(db, agent, before)


@lru_cache(maxsize=1)
def adapter():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "aisc-cc-provider"))


def catalog(agent, *, snapshot=None):
    """Return only third-party rows carrying their own static API credentials."""
    api = adapter()
    result = {}
    active = False
    for row in snapshot if snapshot is not None else api["read_snapshot"](agent):
        settings = row["settings"]
        auth = settings.get("auth") or {}
        meta = row["meta"]
        if (row["id"] in {"official", f"{agent}-official"}
                or row.get("category", "").lower() == "official" or meta.get("codexOfficial")
                or meta.get("providerType") in ("codex_oauth", "github_copilot")
                or meta.get("authBinding") or auth.get("tokens")):
            continue
        # cc-switch can mirror the *current* Codex key into other rows' auth.
        # Only the provider's own TOML key may leave the machine on its behalf.
        if agent == "codex":
            row = {**row, "settings": {**settings, "auth": {}}}
        view = api["provider_view"](agent, row, reveal=True)
        active |= bool(view["base_url"] and row["is_current"])
        key = view.get("api_key", "")
        if not view["base_url"] or key in {"", "PROXY_MANAGED"} or key.startswith(("sk-ant-oat", "sk-ant-ort")):
            continue
        models = [view["model"], *(m["model"] for m in view["model_catalog"])]
        models.extend(view["role_env"].get(k) for k in api["_CLAUDE_MODEL_ROLE_KEYS"])
        # [1m] is a CLI context-window option and is stripped on the wire.
        models = sorted({re.sub(r"\[1m\]$", "", m, flags=re.I) for m in models if m})
        view["queue_enabled"] = bool(row.get("queued"))
        view["aggregate_policy"] = meta.get("aiscAggregatePolicy", "inherit")
        view["routing_policy"] = meta.get("aiscRoutingPolicy", "inherit")
        result[row["id"]] = (view, models)
    return result, active


def eligible(view, mode="routing"):
    """Read aggregate policy only while migrating. Disabled overrides current."""
    if view.get("official"):
        return False
    setting = view.get(f"{mode}_policy", "inherit")
    if setting == "disabled":
        return False
    return (view.get("is_current") or setting == "enabled"
            or (setting == "inherit" and view.get("queue_enabled", False)))


def official_candidates(agent, *, snapshot=None):
    """Secret-free official rows for direct selection only."""
    api = adapter()
    result = {}
    canonical = f"{agent}-official"
    for row in snapshot if snapshot is not None else api["read_snapshot"](agent):
        view = api["provider_view"](agent, row)
        rid = str(row.get("id") or "")
        official = (rid == canonical
                    or (agent == "codex" and bool(api["_is_official_codex_row"](row)))
                    or (rid == "default" and not view.get("base_url")
                        and not view.get("has_api_key") and not view.get("model")
                        and not view.get("model_catalog")))
        if not official:
            continue
        meta = row.get("meta") or {}
        view["official"] = True
        view["queue_enabled"] = False
        view["routing_policy"] = meta.get("aiscRoutingPolicy", "inherit")
        models = [view.get("model") or ""]
        models.extend((m or {}).get("model") for m in view.get("model_catalog") or [])
        models.extend((view.get("role_env") or {}).get(k)
                      for k in api.get("_CLAUDE_MODEL_ROLE_KEYS", ()))
        result[rid] = (view, sorted({re.sub(r"\[1m\]$", "", str(m), flags=re.I)
                                     for m in models if m}))
    if canonical in result:
        result.pop("default", None)  # legacy alias, not a second account
    return result


def candidate_catalog(agent):
    """Include official rows for display, never for the native queue."""
    snapshot = adapter()["read_snapshot"](agent)
    providers, active = catalog(agent, snapshot=snapshot)
    return {**official_candidates(agent, snapshot=snapshot), **providers}, active


def _ordered_items(db, agent, providers):
    """Apply the agent's global fallback order to a provider mapping.

    Providers missing from `provider_order` (e.g. newly added rows) keep the
    catalog's own order after the explicitly ordered ones."""
    used = set()
    items = []
    for row in db.execute("SELECT pid FROM provider_order WHERE agent=? ORDER BY seq",
                          (agent,)):
        pid = row[0]
        if pid in providers and pid not in used:
            items.append((pid, providers[pid]))
            used.add(pid)
    items.extend((pid, entry) for pid, entry in providers.items() if pid not in used)
    return items


def _mode_row(db, agent):
    """The explicitly persisted mode row; None when the user never chose."""
    row = db.execute("SELECT value FROM mode WHERE agent=?", (agent,)).fetchone()
    return row[0] if row else None


def _save_direct_selection(db, agent):
    """Freeze the current direct choice before routing takes over
    cc-switch's `is_current` (subitem 5: the two selections stay independent)."""
    snapshot = adapter()["read_snapshot"](agent)
    current = next((row["id"] for row in snapshot if row["is_current"]), None)
    if current:
        db.execute("INSERT OR REPLACE INTO direct_selection VALUES(?,?)",
                   (agent, current))


def picker_before_switch(agent):
    # cc-switch can replace settings.json wholesale, including user edits.
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    if agent == "claude" and root:
        path = Path(root) / "settings.json"
        if path.is_file():
            settings = json.loads(path.read_text(encoding="utf-8"))
            return settings.get("modelPicker"), settings.get("model")
    return ...


def refresh_claude_picker(before=...):
    """Reconcile the picker after a provider edit or container restart."""
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    if root:
        obsolete = Path(root) / "commands" / "models.md"
        # Only the exact b23 factory file. Do not follow a user's command links.
        if (not obsolete.parent.is_symlink() and not obsolete.is_symlink()
                and obsolete.is_file() and obsolete.stat().st_size == 648
                and hashlib.sha256(obsolete.read_bytes()).hexdigest()
                == "2750e565f1340ff3ff455088dca332d5a48a4518be8359115dff3eea1a096eb8"):
            obsolete.unlink(missing_ok=True)
    path = state_path()
    if path and path.is_file():
        with state() as db:
            _sync_picker(db, "claude", before)


def _personal_picker(current, saved):
    """Remove only unchanged injected options from a picker edited in place."""
    applied = json.loads(saved["applied"])
    original = json.loads(saved["original"])
    if current == applied:
        return original
    if not isinstance(current, dict) or not isinstance(current.get("options"), list):
        return current
    additions = [row for row in current["options"] if row not in applied["options"]]
    if len(additions) == len(current["options"]):
        return current  # User supplied a replacement picker.
    personal = dict(original or {})
    if additions:
        personal["options"] = [row for row in personal.get("options", [])
                               if row not in additions] + additions
    for key, value in current.items():
        if key != "options" and value != applied.get(key):
            personal[key] = value
    return personal or original


def _sync_picker(db, agent, before=...):
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    if agent != "claude" or not root:
        return
    path = Path(root) / "settings.json"
    if not path.is_file():
        return
    db.execute("CREATE TABLE IF NOT EXISTS picker(path TEXT PRIMARY KEY, original TEXT, applied TEXT)")
    saved = db.execute("SELECT original, applied FROM picker WHERE path=?", (str(path),)).fetchone()
    settings = json.loads(path.read_text(encoding="utf-8"))
    current = settings.get("modelPicker")
    current_model = settings.get("model")
    original, selected = (current, current_model) if before is ... else before
    if saved:
        if before is ... and current is None:
            original = json.loads(saved["original"])
        else:
            original = _personal_picker(original, saved)
    # Restore a user's settings once when retiring a previously injected picker.
    if saved:
        if {"model": selected} in json.loads(saved["applied"])["options"]:
            default = db.execute("SELECT model FROM picker_default WHERE path=?", (str(path),)).fetchone()
            selected = default["model"] if default else None
        db.execute("DELETE FROM picker WHERE path=?", (str(path),))
        db.execute("DELETE FROM picker_default WHERE path=?", (str(path),))
    elif before is ...:
        return
    elif not original:
        selected = current_model
    target = original
    if current == target and current_model == selected:
        return
    if selected is None:
        settings.pop("model", None)
    else:
        settings["model"] = selected
    if target is None:
        settings.pop("modelPicker", None)
    else:
        settings["modelPicker"] = target
    with tempfile.TemporaryDirectory(dir=root) as directory:
        tmp = Path(directory) / "settings.json"
        tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.chmod(0o600)
        os.replace(tmp, path)


def prepare_upgrade(agent):
    """Freeze the legacy pool before cc-switch changes current or queue flags."""
    with state() as db:
        db.execute("BEGIN IMMEDIATE")
        mode = _mode_row(db, agent)
        if mode in (None, "aggregate"):
            third, _ = catalog(agent)
            items = _ordered_items(db, agent, third)
            for pid, (view, _) in items:
                policy = "enabled" if eligible(view, "aggregate") else "disabled"
                adapter()["_db_merge_meta"](agent, pid, {"aiscRoutingPolicy": policy})
            # Native queue moves also mutate sort_index. Freeze the implicit
            # tail, including inactive cards, before the first such move.
            _append_order(db, agent, items)
            db.execute("INSERT OR REPLACE INTO mode VALUES(?, 'routing')", (agent,))
            db.execute("INSERT OR REPLACE INTO pending_route VALUES(?)", (agent,))
        return bool(db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone())


def _append_order(db, agent, items):
    offset = db.execute("SELECT COALESCE(MAX(seq), -1)+1 FROM provider_order WHERE agent=?",
                        (agent,)).fetchone()[0]
    db.executemany("INSERT OR IGNORE INTO provider_order VALUES(?,?,?)",
                   [(agent, offset + i, pid) for i, (pid, _) in enumerate(items)])


def _failure(db, agent):
    return db.execute("SELECT status, detail, remaining FROM route_failure WHERE agent=?",
                      (agent,)).fetchone()


def _diagnostic(error):
    # Allowlist known cc-switch operations and bounded numeric fields. Even
    # masked upstream output can contain credentials unknown to the adapter.
    known = re.search(
        r"(?:claude|codex) (?:port [0-9]{1,5} occupied|"
        r"(?:proxy|failover|provider) (?:enable|disable|config|add|remove|move|clear|switch) failed \(exit -?[0-9]{1,3}\))"
        r"|Route sync incomplete|Cannot verify (?:empty (?:claude|codex) failover queue|previous (?:claude|codex) route)"
        r"|Cannot (?:read|verify) (?:claude|codex) (?:CLI endpoint on port [0-9]{1,5}|proxy (?:configuration|status|"
        r"listener on port [0-9]{1,5}|and automatic failover)|failover queue(?: order)?)"
        r"|migrate port [0-9]{1,5} to [0-9]{1,5}", str(error))
    if known:
        return "cc-switch: " + known[0]
    if isinstance(error, subprocess.TimeoutExpired):
        return "cc-switch: timeout"
    if isinstance(error, sqlite3.Error):
        return "cc-switch: cannot access routing database"
    if isinstance(error, OSError):
        return "cc-switch: cannot access configuration or run command"
    return "cc-switch: cannot apply or verify native routing"


def _record_failure(db, agent, error, remaining):
    # Persist only trusted diagnostics, never stderr, paths or request data.
    cause = error.__cause__ if isinstance(error, RouteError) and error.__cause__ else error
    status = getattr(cause, "sync_state", "failed")
    detail = _diagnostic(cause)
    if status in ("waiting_tabs", "rollback_failed"):
        remaining = 0
    db.execute("INSERT OR REPLACE INTO pending_route VALUES(?)", (agent,))
    db.execute("INSERT OR REPLACE INTO route_failure VALUES(?,?,?,?)",
               (agent, status, detail, remaining))


def restore_native_route(agent, before=..., *, pending_only=False, has_open_tabs=True, retry=None):
    pending = prepare_upgrade(agent)
    if pending_only and not pending:
        return False
    with state() as db:
        db.execute("BEGIN IMMEDIATE")
        if _mode_row(db, agent) != "routing":
            return False
        if pending_only and not db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone():
            return False
        # Check the budget and apply the latest intent under the same write lock.
        failure = _failure(db, agent)
        # A patrol cannot infer tab state or start a new recovery round.
        if retry == "patrol" and failure:
            return False
        remaining = 3
        if retry == "resume" and (not failure or failure["status"] != "waiting_tabs"):
            return False
        if retry == "auto_retry":
            if not failure or not failure["remaining"] or failure["status"] == "waiting_tabs":
                return False
            remaining = failure["remaining"] - 1
        try:
            if before is ...:
                before = picker_before_switch(agent)
            _sync_queue(db, agent, has_open_tabs)
            _sync_picker(db, agent, before)
        except Exception as exc:
            _record_failure(db, agent, exc, remaining)
            db.commit()
            if retry:
                return False
            raise
        db.execute("DELETE FROM pending_route WHERE agent=?", (agent,))
    return True


def _sync_queue(db, agent, has_open_tabs):
    api = adapter()
    third, _ = catalog(agent)
    ordered = []
    for pid, (view, _) in _ordered_items(db, agent, third):
        enabled = eligible(view)
        if enabled:
            ordered.append(pid)
        # Both queue membership and current can change during native sync.
        if view.get("routing_policy", "inherit") == "inherit":
            setting = "enabled" if enabled else "disabled"
            api["_db_merge_meta"](agent, pid, {"aiscRoutingPolicy": setting})
    try:
        if not api["sync_native_queue"](agent, ordered, has_open_tabs=has_open_tabs):
            check_entrypoint(agent, ordered)
    except api["AdapterError"] as exc:
        raise RouteError(str(exc)) from exc


def check_entrypoint(agent, ordered):
    api = adapter()
    api["verify_native_queue"](agent, ordered)
    check_native_url(agent, api["NATIVE_PORTS"][agent])


def check_native_url(agent, port):
    if agent == "claude":
        path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "settings.json"
        url = json.loads(path.read_text()).get("env", {}).get("ANTHROPIC_BASE_URL", "")
    else:
        path = adapter()["_codex_config_dir"]() / "config.toml"
        data = tomllib.loads(path.read_text())
        url = data.get("model_providers", {}).get(data.get("model_provider"), {}).get("base_url", "")
    expected = f"http://127.0.0.1:{port}" + ("/v1" if agent == "codex" else "")
    if url != expected:
        raise RouteError(f"Cannot verify {agent} CLI endpoint on port {port}")


def _check_remaining(providers, pid, setting):
    candidate = providers[pid][0]
    if (eligible(candidate) and not eligible(dict(candidate, routing_policy=setting))
            and not any(eligible(view) for other, (view, _) in providers.items() if other != pid)):
        raise LastProviderError("Cannot disable the last enabled routing provider with open tabs")


def _same_route(db, agent, order, providers):
    """Under the routing write lock, prove the existing intent is already live."""
    if (_mode_row(db, agent) != "routing" or _failure(db, agent)
            or db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone()):
        return False
    saved = [row[0] for row in db.execute(
        "SELECT pid FROM provider_order WHERE agent=? ORDER BY seq", (agent,))]
    if saved != order:
        return False
    # Include disabled candidates and the implicit tail in the policy check.
    items = _ordered_items(db, agent, providers)
    if any(view.get("routing_policy") not in ("enabled", "disabled")
           for _, (view, _) in items if not view.get("official")):
        return False
    ordered = [pid for pid, (view, _) in items if eligible(view)]
    if not ordered:
        return False
    api = adapter()
    try:
        with api["_catalog_transaction"]() if agent == "codex" else nullcontext():
            if agent == "claude" and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='picker'").fetchone():
                path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "settings.json"
                if db.execute("SELECT 1 FROM picker WHERE path=?", (str(path),)).fetchone():
                    return False
            check_entrypoint(agent, ordered)
            if not api["native_profile_matches"](agent, ordered):
                return False
            # Even list can rewrite native state. Re-read the daemon, queue
            # and endpoint after the last CLI command, before skipping writes.
            check_entrypoint(agent, ordered)
            return candidate_catalog(agent)[0] == providers
    except (KeyError, TypeError, ValueError, AttributeError, OSError, sqlite3.Error,
            subprocess.TimeoutExpired, api["AdapterError"]):
        # Unreadable or drifting state must go through durable recovery.
        return False


def control(agent, request):
    action = request.get("action", "get")
    if action in ("retry", "resume", "auto_retry"):
        restore_native_route(agent, pending_only=True, retry=action,
                             has_open_tabs=request.get("has_open_tabs") is not False)
        action = "get"
    if action not in ("get", "mode", "eligibility", "reorder"):
        raise RouteError("Unknown routing operation")
    # Reads may record drift, but never run a potentially disruptive repair.
    prepare_upgrade(agent)
    with state() as db:
        if action == "reorder":
            db.execute("BEGIN IMMEDIATE")
        providers, active = candidate_catalog(agent)
        changing = action != "get"
        if changing:
            before = picker_before_switch(agent)
        if action == "eligibility":
            pid, setting = request.get("provider"), request.get("policy")
            pool = request.get("mode", "routing")
            if pool != "routing":
                raise RouteError("Invalid mode for the candidate pool")
            if pid not in providers or setting not in ("inherit", "enabled", "disabled"):
                raise RouteError("Invalid candidate provider setting")
            if providers[pid][0].get("official"):
                raise RouteError(
                    "Official subscription is direct-only and cannot join routing")
            guard = request.get("has_open_tabs") and setting != "enabled"
            if guard:
                _check_remaining(providers, pid, setting)
            # cc-switch metadata lives in a separate database. Commit the
            # retry marker before the first non-transactional write.
            if _mode_row(db, agent) == "routing":
                db.execute("INSERT OR REPLACE INTO pending_route VALUES(?)", (agent,))
                db.commit()
                # Two panels can both have seen two candidates. Serialize
                # the final check and metadata write with native queue sync.
                db.execute("BEGIN IMMEDIATE")
                if guard:
                    _check_remaining(catalog(agent)[0], pid, setting)
            adapter()["_db_merge_meta"](agent, pid, {"aiscRoutingPolicy": setting})
        elif action == "reorder":
            # Lenient by design: `order` may cover only part of the candidate
            # pool. `_ordered_items` appends any provider not listed here (e.g.
            # a newly added one) after the explicitly ordered ones in catalog
            # order, so a partial list never drops providers from the chain.
            order = request.get("order")
            if (not isinstance(order, list) or not order
                    or any(not isinstance(pid, str) for pid in order)
                    or len(set(order)) != len(order)
                    or any(pid not in providers for pid in order)):
                raise RouteError("Provide a unique order drawn from the candidate providers")
            if _same_route(db, agent, order, providers):
                changing = False
            else:
                db.execute("DELETE FROM provider_order WHERE agent=?", (agent,))
                db.executemany("INSERT INTO provider_order VALUES(?,?,?)",
                               [(agent, seq, pid) for seq, pid in enumerate(order)])
        if action == "mode":
            mode = request.get("mode")
            if mode not in ("direct", "routing"):
                raise RouteError("Invalid routing mode")
            previous_mode = _mode_row(db, agent)
            if previous_mode in (None, "direct") and mode != "direct":
                _save_direct_selection(db, agent)
            if mode == "direct":
                # Restore the direct-mode choice saved when the user left it;
                # fall back to cc-switch's current row (old behavior) when the
                # saved provider was removed meanwhile.
                api = adapter()
                snapshot = api["read_snapshot"](agent)
                saved = db.execute(
                    "SELECT pid FROM direct_selection WHERE agent=?", (agent,)).fetchone()
                saved_id = saved[0] if saved else None
                target = next((row["id"] for row in snapshot
                               if row["id"] == saved_id), None)
                if target is None:
                    target = next((row["id"] for row in snapshot if row["is_current"]), None)
                if target:
                    api["op_switch"](agent, target)
            db.execute("INSERT OR REPLACE INTO mode VALUES(?,?)", (agent, mode))
        mode = (db.execute("SELECT value FROM mode WHERE agent=?", (agent,)).fetchone()
                or ("direct",))[0]
        if changing:
            if mode == "routing":
                # Persist the intended order/mode before native edits. Reuse
                # startup recovery to apply the committed intent.
                db.execute("INSERT OR REPLACE INTO pending_route VALUES(?)", (agent,))
                db.commit()
                restore_native_route(agent, before, pending_only=True,
                                     has_open_tabs=request.get("has_open_tabs") is not False)
            else:
                _sync_picker(db, agent, before)
                db.execute("DELETE FROM pending_route WHERE agent=?", (agent,))
            # op_switch can change both current and inherited eligibility.
            # Return the post-switch snapshot to the sidebar in this response.
            providers, active = candidate_catalog(agent)
        pending = db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone()
        if action == "get" and mode == "routing" and not pending:
            try:
                ordered = [pid for pid, (view, _) in _ordered_items(db, agent, providers)
                           if eligible(view)]
                check_entrypoint(agent, ordered)
            except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.Error,
                    subprocess.TimeoutExpired, adapter()["AdapterError"]) as exc:
                db.execute("BEGIN IMMEDIATE")
                if not _failure(db, agent) and _mode_row(db, agent) == "routing":
                    _record_failure(db, agent, exc, 3)
                pending = True
        if not changing and pending and not db.in_transaction and not _failure(db, agent):
            # An older image or an interrupted write may leave only the intent.
            # Recheck under the write lock so polling cannot refill a used budget.
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone()
            if pending and not _failure(db, agent):
                _record_failure(db, agent, RouteError("Route sync incomplete"), 3)
        failure = _failure(db, agent) if pending else None
        return {"mode": mode, "active": active, "sync_pending": bool(pending),
                **({"sync_state": failure["status"], "sync_detail": failure["detail"],
                    "retries_left": failure["remaining"]} if failure else {}),
                "providers": [{"id": pid, "name": view["name"], "models": models,
                               "current": bool(view.get("is_current")),
                               "official": bool(view.get("official")),
                               "enabled": bool(view.get("is_current")) if mode == "direct"
                               else bool(eligible(view)),
                               "queue_enabled": bool(view.get("queue_enabled")),
                               "policy": view.get("routing_policy", "inherit")}
                              for pid, (view, models) in _ordered_items(db, agent, providers)]}


if __name__ == "__main__":
    modes = []
    for engine in ("claude", "codex"):
        try:
            prepare_upgrade(engine)
            modes.append(policy(engine))
        except Exception:
            # Do not write ports or import providers on an unknown mode.
            # restore-ports retries each engine independently after daemon startup.
            modes.append("unknown")
    print(*modes)
