"""Model routing policy and one-shot confirmations shared by the UI adapter and shim."""
import hashlib
import json
import os
import re
import runpy
import socket
import sqlite3
import tempfile
import time
import tomllib
import uuid
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit


class RouteError(ValueError):
    pass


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
        db.execute("""CREATE TABLE IF NOT EXISTS rule(agent TEXT, model TEXT, targets TEXT NOT NULL,
                      PRIMARY KEY(agent, model))""")
        db.execute("""CREATE TABLE IF NOT EXISTS confirmation(id TEXT PRIMARY KEY, scope TEXT,
                      agent TEXT, model TEXT, preferred TEXT, alternate TEXT, session TEXT,
                      expires REAL, decision TEXT)""")
        db.execute("CREATE TABLE IF NOT EXISTS revision(agent TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        # D-19: one global fallback order per agent, shared by routing and
        # aggregate. Rows absent here fall back to the catalog's own order.
        db.execute("""CREATE TABLE IF NOT EXISTS provider_order(agent TEXT, seq INTEGER,
                      pid TEXT, PRIMARY KEY(agent, pid))""")
        # D-20 subitem 5: the direct-mode selection is independent of the
        # routing/aggregate candidate pools. Save it when leaving direct so
        # switching back restores the same provider instead of the routing
        # head cc-switch was pointed at.
        db.execute("""CREATE TABLE IF NOT EXISTS direct_selection(agent TEXT PRIMARY KEY,
                      pid TEXT NOT NULL)""")
        # Separate table keeps B4 confirmations readable across upgrades.
        db.execute("CREATE TABLE IF NOT EXISTS model_choice(id TEXT PRIMARY KEY, options TEXT, selected TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS failover_notice(scope TEXT PRIMARY KEY, expires REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS pending_route(agent TEXT PRIMARY KEY)")
        db.commit()
        yield db


def policy(agent):
    path = state_path()
    if not path or not path.exists():
        return "direct", 0
    with state() as db:
        row = db.execute("""SELECT (SELECT value FROM mode WHERE agent=?),
                            (SELECT value FROM revision WHERE agent=?)""", (agent, agent)).fetchone()
        return row[0] or "direct", row[1] or 0


def routing(agent):
    return policy(agent)[0] == "routing"


def changed(db, agent):
    db.execute("""INSERT INTO revision VALUES(?,1) ON CONFLICT(agent)
                  DO UPDATE SET value=value+1""", (agent,))
    db.execute("UPDATE confirmation SET decision='cancel' WHERE agent=?", (agent,))


def invalidate(agent):
    with state() as db:
        changed(db, agent)


def pin_direct(agent, before=...):
    with state() as db:
        db.execute("INSERT OR REPLACE INTO mode VALUES(?, 'direct')", (agent,))
        changed(db, agent)
        _sync_picker(db, agent, "direct", before)


@lru_cache(maxsize=1)
def adapter():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "aisc-cc-provider"))


def catalog(agent):
    """Return only third-party rows carrying their own static API credentials."""
    api = adapter()
    result = {}
    active = False
    for row in api["read_snapshot"](agent):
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
        view["transport_meta"] = {k: meta[k] for k in ("isFullUrl", "apiKeyField") if k in meta}
        models = [view["model"], *(m["model"] for m in view["model_catalog"])]
        models.extend(view["role_env"].get(k) for k in api["_CLAUDE_MODEL_ROLE_KEYS"])
        # [1m] is a CLI context-window option and is stripped on the wire.
        models = sorted({re.sub(r"\[1m\]$", "", m, flags=re.I) for m in models if m})
        if agent == "claude":
            view["key_env"] = next(k for k in api["_CLAUDE_SECRET_KEYS"] if settings["env"].get(k))
        view["queue_enabled"] = bool(row.get("queued"))
        view["aggregate_policy"] = meta.get("aiscAggregatePolicy", "inherit")
        view["routing_policy"] = meta.get("aiscRoutingPolicy", "inherit")
        result[row["id"]] = (view, models)
    return result, active


def eligible(view, mode="aggregate"):
    """Candidate-pool membership for one mode. Routing and aggregate persist
    separate policies (Q7b), so switching modes never clears another pool.
    An explicit `disabled` policy wins over `is_current` — 停用 = 移出候选.

    D-4 / D-20 subitem 6: the official subscription is DIRECT-ONLY. It still
    rides the candidate list (so the sidebar can show it) but can never be a
    routing or aggregate member — no policy can override that."""
    if view.get("official"):
        return False
    setting = view.get(f"{mode}_policy", "inherit")
    if setting == "disabled":
        return False
    return (view.get("is_current") or setting == "enabled"
            or (setting == "inherit" and view.get("queue_enabled", False)))


def official_candidates(agent):
    """Official subscription rows for display and direct-mode selection.

    D-4 (corrected D-11 wording): official = direct-only. The row still rides
    the UI candidate list so the sidebar can show/select it in direct mode,
    but `eligible()` hard-blocks it from routing/aggregate. Its credentials
    are hosted by cc-switch (`cc-switch.db`) and never enter the isolated
    third-party worker catalog (`catalog`, see the B5 security boundary); the
    view stays secret-free (provider_view without reveal)."""
    api = adapter()
    result = {}
    canonical = f"{agent}-official"
    for row in api["read_snapshot"](agent):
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
        view["aggregate_policy"] = meta.get("aiscAggregatePolicy", "inherit")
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
    """The UI candidate pool: dispatchable third-party rows plus the official
    subscription rows. Official is display/direct-only (D-4), so it appears
    here but `eligible()` never admits it to routing/aggregate. Runtime
    routing/aggregate dispatch still reads `catalog` directly."""
    providers, active = catalog(agent)
    return {**official_candidates(agent), **providers}, active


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
    """Freeze the current direct choice before routing/aggregate takes over
    cc-switch's `is_current` (subitem 5: the two selections stay independent)."""
    snapshot = adapter()["read_snapshot"](agent)
    current = next((row["id"] for row in snapshot if row["is_current"]), None)
    if current:
        db.execute("INSERT OR REPLACE INTO direct_selection VALUES(?,?)",
                   (agent, current))


def claude_wire_model(model, mode):
    """Resolve cc-switch's synthetic role ID only for the active provider."""
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    if not root or not model.startswith("claude-"):
        return model
    try:
        env = json.loads((Path(root) / "settings.json").read_text(encoding="utf-8")).get("env") or {}
    except (OSError, ValueError):
        return model
    for role in ("OPUS", "SONNET", "HAIKU"):
        key = f"ANTHROPIC_DEFAULT_{role}_MODEL"
        if env.get(key) != model or not env.get(key + "_NAME"):
            continue
        providers, _ = catalog("claude")
        for view, models in providers.values():
            if view.get("is_current") and eligible(view, mode):
                roles = view.get("role_env") or {}
                target = roles.get(key) or roles.get("ANTHROPIC_MODEL")
                if target:
                    target = re.sub(r"\[1m\]$", "", target, flags=re.I)
                    if target in models:
                        return target
        break
    return model


# Native role IDs from the bundled Claude Code 2.1.346 and cc-switch 5.13.0
# stubs. A blank mapping must never accept arbitrary third-party IDs.
_NATIVE_ROLES = frozenset({
    "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5",
    "claude-haiku-5-5", "claude-haiku-4-5", "claude-fable-5-2", "claude-fable-5",
})


def offered_models(agent, models):
    return _NATIVE_ROLES if agent == "claude" and not models else models


def offers(agent, models, model):
    return model in offered_models(agent, models)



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
            _sync_picker(db, "claude", _mode_row(db, "claude") or "direct", before)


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


def _sync_picker(db, agent, mode, before=...):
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
    pool = {}
    if mode == "aggregate":
        providers, active = catalog(agent)
        if active:
            pool = _aggregate_pool(db, agent, providers)
    options = [{"model": model} for model in _aggregate_ids(pool.values())]
    # Claude saves a native /model selection separately and appends it to
    # the menu even if that option has since been withdrawn.
    db.execute("CREATE TABLE IF NOT EXISTS picker_default(path TEXT PRIMARY KEY, model TEXT)")
    default = db.execute("SELECT model FROM picker_default WHERE path=?", (str(path),)).fetchone()
    if not saved and not options:
        selected = current_model
    personal_model = selected
    if saved and {"model": selected} in json.loads(saved["applied"])["options"]:
        personal_model = default["model"] if default else None
        if {"model": selected} not in options:
            selected = personal_model
    if options:
        db.execute("INSERT OR REPLACE INTO picker_default VALUES(?,?)", (str(path), personal_model))
        target = {"options": options, "replaceBuiltInOptions": all(ids for _, ids in pool.values())}
        db.execute("INSERT OR REPLACE INTO picker VALUES(?,?,?)",
                   (str(path), json.dumps(original), json.dumps(target)))
    elif saved or before is not ...:
        target = original
        db.execute("DELETE FROM picker WHERE path=?", (str(path),))
        db.execute("DELETE FROM picker_default WHERE path=?", (str(path),))
    else:
        return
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


def _dispatchable_ordered(db, agent, mode, third):
    """Eligible third-party providers in the user's card order."""
    dispatchable = {pid: entry for pid, entry in third.items()
                    if eligible(entry[0], mode) and (native_route(agent, mode) or agent == "claude" or entry[1])}
    if not dispatchable:
        return []
    return [pid for pid, _ in _ordered_items(db, agent, dispatchable)]


def native_route(agent, mode):
    return agent in ("claude", "codex") and mode == "routing"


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
            changed(db, agent)
        return bool(db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone())


def _append_order(db, agent, items):
    offset = db.execute("SELECT COALESCE(MAX(seq), -1)+1 FROM provider_order WHERE agent=?",
                        (agent,)).fetchone()[0]
    db.executemany("INSERT OR IGNORE INTO provider_order VALUES(?,?,?)",
                   [(agent, offset + i, pid) for i, (pid, _) in enumerate(items)])


def restore_native_route(agent, before=..., *, pending_only=False):
    pending = prepare_upgrade(agent)
    if (pending_only and not pending) or not native_route(agent, "routing") or not routing(agent):
        return False
    with state() as db:
        db.execute("BEGIN IMMEDIATE")
        if not native_route(agent, _mode_row(db, agent)):
            return False
        if pending_only and not db.execute("SELECT 1 FROM pending_route WHERE agent=?", (agent,)).fetchone():
            return False
        if before is ...:
            before = picker_before_switch(agent)
        _repoint_active_pool(db, agent, "routing")
        _sync_picker(db, agent, "routing", before)
        db.execute("DELETE FROM pending_route WHERE agent=?", (agent,))
    return True


def _switch_pool_head(agent, third, ordered, mode):
    head = ordered[0] if ordered else None
    # A change of dispatch head must not remove the former current provider
    # or enroll the new one in the other mode. Pin only inherited memberships
    # that would flip as a side effect of cc-switch updating is_current.
    api = adapter()
    for pid, (view, _) in third.items():
        current = bool(view.get("is_current"))
        if native_route(agent, mode):
            # Queue membership and is_current both feed legacy inheritance.
            # Freeze inherited policies before changing either native flag.
            if view.get("routing_policy", "inherit") == "inherit":
                setting = "enabled" if eligible(view, "routing") else "disabled"
                api["_db_merge_meta"](agent, pid, {"aiscRoutingPolicy": setting})
            continue
        if current == (pid == head) or view.get("queue_enabled"):
            continue
        pins = {key: "enabled" if current else "disabled"
                for mode, key in (("routing", "aiscRoutingPolicy"),
                                  ("aggregate", "aiscAggregatePolicy"))
                if view.get(f"{mode}_policy", "inherit") == "inherit"}
        if pins:
            api["_db_merge_meta"](agent, pid, pins)
    if native_route(agent, mode):
        try:
            api["sync_native_queue"](agent, ordered)
        except api["AdapterError"] as exc:
            raise RouteError(str(exc)) from exc
        if ordered:
            check_entrypoint(agent, True)
        return
    api["op_switch"](agent, head)
    api["_point_stub_at_shim"](agent)


def _repoint_active_pool(db, agent, mode):
    """Refresh the dispatch head after changing order or membership."""
    if (_mode_row(db, agent) or "direct") != mode:
        return
    third, _ = catalog(agent)
    ordered = _dispatchable_ordered(db, agent, mode, third)
    if ordered or native_route(agent, mode):
        _switch_pool_head(agent, third, ordered, mode)


def aggregate_providers(agent):
    providers, active = catalog(agent)
    if not active:
        raise RouteError("Aggregate routing requires an active third-party connection")
    with state() as db:
        return _aggregate_pool(db, agent, providers)


def _aggregate_pool(db, agent, providers):
    pool = {pid: entry for pid, entry in providers.items() if eligible(entry[0])}
    return dict(_ordered_items(db, agent, pool))


def aggregate_models(agent):
    """The aggregate pool's model names as one ordered, deduplicated union.

    Display-only counterpart to ``aggregate_providers`` (b23 / D-20 subitem 8):
    provider order is the user's fallback order, so a model offered by several
    providers keeps the first position and appears once. No provider source is
    attached here — dispatch still happens in ``aisc-model-shim._aggregate``,
    which sends a name to the first provider that offers it."""
    return _aggregate_ids(aggregate_providers(agent).values())


def _aggregate_ids(entries):
    seen = {}
    for _, models in entries:
        for model in models:
            seen.setdefault(model, None)
    return list(seen)


def rules(db, agent):
    return {r["model"]: json.loads(r["targets"]) for r in db.execute(
        "SELECT model, targets FROM rule WHERE agent=?", (agent,))}


def candidates(agent, model):
    """Ordered fallback chain for one model: the global order ∩ routing-eligible
    providers that offer it. The per-model `rule` table is no longer consulted
    (D-19: card order is the chain)."""
    providers, active = catalog(agent)
    if not active:
        raise RouteError("Model routing requires an active third-party connection")
    with state() as db:
        chain = [pid for pid, (view, models) in _ordered_items(db, agent, providers)
                 if offers(agent, models, model) and eligible(view, "routing")]
    if not chain:
        raise RouteError("No enabled provider offers this model")
    return chain, {pid: providers[pid][0] for pid in chain}


def check_entrypoint(agent, native=False):
    api = adapter()
    port = api["SHIM_WIRING"][agent][1 if native else 0]
    if agent == "claude":
        path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "settings.json"
        url = json.loads(path.read_text()).get("env", {}).get("ANTHROPIC_BASE_URL", "")
    else:
        path = api["_codex_config_dir"]() / "config.toml"
        data = tomllib.loads(path.read_text())
        url = data.get("model_providers", {}).get(data.get("model_provider"), {}).get("base_url", "")
    entry = urlsplit(url)
    if entry.hostname != "127.0.0.1" or entry.port != port or not api["_tcp_listening"](port, attempts=1):
        raise RouteError("Re-activate a third-party provider and reopen sessions using the old connection")


def notify_failover():
    # Coalesce bursts into one transient notice per container. Never store request data.
    with state() as db:
        db.execute("INSERT OR REPLACE INTO failover_notice VALUES(?,?)",
                   (socket.gethostname(), time.time() + 30))


def control(agent, request):
    action = request.get("action", "get")
    if action not in ("pending", "decide"):
        restore_native_route(agent, pending_only=True)
    scope = socket.gethostname()
    with state() as db:
        if action == "pending":
            rows = db.execute("""SELECT c.id,agent,model,preferred,alternate,session,options FROM confirmation c
                                 LEFT JOIN model_choice USING(id)
                                 WHERE scope=? AND decision IS NULL AND expires>? ORDER BY expires""",
                              (scope, time.time()))
            result = {"pending": [{**dict(r), "options": json.loads(r["options"] or "[]")} for r in rows]}
            if db.execute("SELECT 1 FROM failover_notice WHERE scope=?", (scope,)).fetchone():
                notice = db.execute("DELETE FROM failover_notice WHERE scope=? RETURNING expires", (scope,)).fetchone()
                if notice and notice[0] > time.time():
                    result["failover"] = True
            return result
        if action == "decide":
            decision = request.get("decision")
            if decision not in ("confirm", "cancel"):
                raise RouteError("Invalid decision")
            key = request.get("id")
            choice = db.execute("SELECT options FROM model_choice WHERE id=?", (key,)).fetchone()
            if choice and decision == "confirm":
                selected = request.get("model")
                if selected not in json.loads(choice[0]):
                    raise RouteError("Select one of the offered models")
                db.execute("UPDATE model_choice SET selected=? WHERE id=?", (selected, key))
            count = db.execute("""UPDATE confirmation SET decision=? WHERE id=? AND agent=?
                                  AND scope=? AND decision IS NULL AND expires>?""",
                               (decision, request.get("id"), agent, scope, time.time())).rowcount
            if not count:
                raise RouteError("This request is no longer waiting")
            return {}
        providers, active = candidate_catalog(agent)
        changing = action in ("mode", "save", "eligibility", "reorder")
        if changing:
            before = picker_before_switch(agent)
        if action == "save":
            model = request.get("model")
            targets = request.get("targets")
            if not isinstance(model, str) or not model or not isinstance(targets, list) or not targets:
                raise RouteError("Select a model and preferred provider")
            if any(isinstance(p, str) and p in providers
                   and providers[p][0].get("official") for p in targets):
                raise RouteError(
                    "Official subscription is direct-only and cannot join routing")
            if any(not isinstance(p, str) or p not in providers
                   or model not in providers[p][1]
                   or not eligible(providers[p][0], "routing")
                   for p in targets) or len(set(targets)) != len(targets):
                raise RouteError(
                    "Each allowed provider must be enabled for routing and offer the selected model")
            db.execute("INSERT OR REPLACE INTO rule VALUES(?,?,?)", (agent, model, json.dumps(targets)))
        elif action == "eligibility":
            pid, setting = request.get("provider"), request.get("policy")
            pool = request.get("mode", "routing")
            if pool != "routing":
                raise RouteError("Invalid mode for the candidate pool")
            if pid not in providers or setting not in ("inherit", "enabled", "disabled"):
                raise RouteError("Invalid candidate provider setting")
            if providers[pid][0].get("official"):
                raise RouteError(
                    "Official subscription is direct-only and cannot join routing")
            key = "aiscRoutingPolicy"
            adapter()["_db_merge_meta"](agent, pid, {key: setting})
            changed(db, agent)
            # Enabling the rank-1 provider (or disabling the current head)
            # must move cc-switch's current to the new ordered head.
            _repoint_active_pool(db, agent, pool)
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
            db.execute("DELETE FROM provider_order WHERE agent=?", (agent,))
            db.executemany("INSERT INTO provider_order VALUES(?,?,?)",
                           [(agent, seq, pid) for seq, pid in enumerate(order)])
            # Order is captured per request. Keep pending choices and the
            # policy revision intact so an in-flight fallback can continue.
            active_mode = _mode_row(db, agent) or "direct"
            if active_mode in ("routing", "aggregate"):
                _repoint_active_pool(db, agent, active_mode)
        elif action not in ("get", "mode"):
            raise RouteError("Unknown routing operation")
        if action in ("save", "mode"):
            mode = request.get("mode")
            if mode not in ("direct", "routing"):
                raise RouteError("Invalid routing mode")
            previous_mode = _mode_row(db, agent)
            if previous_mode in (None, "direct") and mode != "direct":
                _save_direct_selection(db, agent)
            if mode == "routing":
                third, _ = catalog(agent)
                ordered = _dispatchable_ordered(db, agent, mode, third)
                _switch_pool_head(agent, third, ordered, mode)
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
            changed(db, agent)
        mode = (db.execute("SELECT value FROM mode WHERE agent=?", (agent,)).fetchone()
                or ("direct",))[0]
        if changing:
            _sync_picker(db, agent, mode, before)
            # op_switch can change both current and inherited eligibility.
            # Return the post-switch snapshot to the sidebar in this response.
            providers, active = candidate_catalog(agent)
        pool = "routing"
        return {"mode": mode, "active": active, "rules": rules(db, agent),
                "providers": [{"id": pid, "name": view["name"], "models": models,
                               "current": bool(view.get("is_current")),
                               "official": bool(view.get("official")),
                               "enabled": bool(view.get("is_current")) if mode == "direct"
                               else bool(eligible(view, pool)),
                               "queue_enabled": bool(view.get("queue_enabled")),
                               "policy": view.get(f"{pool}_policy", "inherit")}
                              for pid, (view, models) in _ordered_items(db, agent, providers)]}


def wait_for_decision(agent, model, preferred, alternate, session, connected, timeout=100, options=()):
    """The request body stays on its HTTP handler's stack, never in the database."""
    key = str(uuid.uuid4())
    # Keep only a UUID suffix for disambiguating concurrent native conversations.
    session_id = re.search(r"[0-9a-fA-F-]{36}$", session)
    label = session_id.group()[-8:] if session_id else key[:8]
    with state() as db:
        db.execute("DELETE FROM confirmation WHERE expires<=?", (time.time(),))
        db.execute("DELETE FROM model_choice WHERE id NOT IN (SELECT id FROM confirmation)")
        if options:
            db.execute("INSERT INTO model_choice VALUES(?,?,NULL)", (key, json.dumps(options)))
        db.execute("INSERT INTO confirmation VALUES(?,?,?,?,?,?,?,?,NULL)",
                   (key, socket.gethostname(), agent, model, preferred, alternate, label, time.time()+timeout))
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and connected():
            with state() as db:
                row = db.execute("""SELECT decision,selected FROM confirmation
                                    LEFT JOIN model_choice USING(id) WHERE id=?""", (key,)).fetchone()
            if not row or row[0]:
                if row and row[0] == "confirm" and connected():
                    return row[1] if options else True
                return False
            time.sleep(0.2)
        return False
    finally:
        with state() as db:
            db.execute("DELETE FROM confirmation WHERE id=?", (key,))
            db.execute("DELETE FROM model_choice WHERE id=?", (key,))


if __name__ == "__main__":
    for engine in ("claude", "codex"):
        prepare_upgrade(engine)
    print(policy("codex")[0])
