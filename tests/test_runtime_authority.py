"""D-212 controlled workspace lifecycle. No Docker or real identities."""
import pytest

from aisc.application import runtime
from tests.test_runtime_lifecycle import HostEngine, RID_A


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("AISC_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    workspace = tmp_path / "ws"
    workspace.mkdir()
    engine = HostEngine()
    engine.authorized = []
    return workspace, tmp_path / "registry", engine


def start(local, authority):
    workspace, registry, engine = local
    return runtime.start_runtime(
        RID_A, str(workspace), "test:local", "host_proxy", "temporary", "workbench",
        engine, registry, ready_timeout=0.2, mount_docker_sock=False,
        _host_authority=authority,
    )


def test_remove_needs_exact_revocation_before_container_disappears(local):
    workspace, registry, engine = local
    revoked = []

    def revoke(identity):
        assert not engine.removed
        revoked.append(identity)
        return True

    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, revoke,
    )
    current = start(local, owner)
    with pytest.raises(runtime.CliError):
        runtime.remove_runtime(RID_A, engine, registry, force=True)
    assert not revoked and not engine.removed
    removed = runtime.remove_runtime(RID_A, engine, registry, force=True, _host_authority=owner)
    assert removed.state == "not_found" and not engine.containers
    assert revoked == engine.authorized == [
        dict(workspace_key=runtime.workspace_key_for(str(workspace)), runtime_id=RID_A,
             container_id=current.container_id)
    ]


def test_ready_timeout_revokes_before_discarding_uncommitted_runtime(local):
    _, _, engine = local
    revoked = []

    def authorize(identity):
        engine.authorized.append(identity)
        engine.ready = False
        return True

    owner = runtime.HostRuntimeAuthority(authorize, lambda i: revoked.append(i) is None)
    with pytest.raises(runtime.CliError) as caught:
        start(local, owner)
    assert "did not become ready" in caught.value.message
    assert revoked == engine.authorized and revoked and not engine.containers


def test_stop_rebuild_switch_revokes_old_container_and_keeps_socket_disabled(local, monkeypatch):
    workspace, registry, engine = local
    monkeypatch.setenv("XDG_CONFIG_HOME", str(workspace.parent / "cfg"))
    monkeypatch.setenv("APPDATA", str(workspace.parent / "cfg"))
    config = workspace / ".aisc"
    config.mkdir()
    (config / "config.json").write_text('{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
    live = []

    def authorize(identity):
        assert not live
        live.append(identity)
        engine.authorized.append(identity)
        return True

    def revoke(identity):
        if live:
            live.remove(identity)
        return True

    owner = runtime.HostRuntimeAuthority(authorize, revoke)
    first = start(local, owner)
    runtime.stop_runtime(RID_A, engine, registry, _host_authority=owner)
    assert not live
    second = runtime.restart_runtime(RID_A, engine, registry, _host_authority=owner)
    assert second.state == "running" and first.container_id != second.container_id
    assert live[0]["container_id"] == second.container_id
    runtime.stop_runtime(RID_A, engine, registry, _host_authority=owner)
    switched = runtime.restart_runtime(RID_A, engine, registry, _host_authority=owner, _network="direct")
    assert switched.network == "direct" and switched.state == "running"
    assert not live and not engine.containers[switched.container_name]["socket"]
    assert len(engine.authorized) == 2


def test_container_change_during_handoff_rolls_back_authority(local):
    _, _, engine = local
    revoked = []

    def authorize(identity):
        engine.authorized.append(identity)
        engine.containers[runtime.container_name_for(RID_A)]["owner"] = "other"
        return True

    authority = runtime.HostRuntimeAuthority(authorize, lambda i: revoked.append(i) is None)
    with pytest.raises(runtime.CliError):
        start(local, authority)
    assert revoked and revoked == engine.authorized

def test_reauthorize_only_current_owned_runtime_without_restarting(local):
    workspace, registry, engine = local
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, lambda _: True,
    )
    current = start(local, owner)
    identity, = engine.authorized
    renew = lambda i: runtime.reauthorize_host_runtime(i, engine, registry, owner, mount_docker_sock=False)
    assert renew(identity)
    assert engine.authorized == [identity, identity]
    for field in identity:
        assert not renew({**identity, field: "c" * 64})
    engine.containers[current.container_name]["owner"] = "other"
    assert not renew(identity)
    assert len(engine.authorized) == 2
    assert not engine.removed

def test_reauthorization_with_changed_owner_revokes_without_destroying_the_terminal(local):
    _, registry, engine = local
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, lambda _: True,
    )
    first = start(local, owner)
    revoked = []

    def changed(identity):
        engine.containers[first.container_name]["owner"] = "other"
        return True

    owner = runtime.HostRuntimeAuthority(changed, lambda i: revoked.append(i) is None)
    assert not runtime.reauthorize_host_runtime(
        engine.authorized[0], engine, registry, owner, mount_docker_sock=False)
    assert revoked == engine.authorized and not engine.removed


@pytest.fixture
def short_data_root(monkeypatch):
    # A registry path includes two full digests before the lock filename.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as root:
        monkeypatch.setenv("AISC_DATA_ROOT", root)
        yield


def test_restart_discovers_only_live_local_host_runtimes_without_issuing_a_grant(local, short_data_root):
    from aisc.application.data_root import workspace_state_dir

    workspace, _, engine = local
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, lambda _: True,
    )
    registry = workspace_state_dir(workspace)
    first = start((workspace, registry, engine), owner)
    identity, = engine.authorized
    discover = lambda: runtime.discover_host_runtimes(engine, mount_docker_sock=False)
    assert discover() == [identity]
    assert runtime.discover_host_runtimes(engine, mount_docker_sock=True) == []
    engine.containers[first.container_name]["owner"] = "other"
    assert discover() == []
    assert engine.authorized == [identity] and not engine.removed


def test_managed_preflight_checks_local_support_without_granting(local, short_data_root, monkeypatch):
    from aisc.cli.commands.runtime import cmd_runtime_preflight

    workspace, _, engine = local
    owner = runtime.HostRuntimeAuthority(engine.authorized.append, engine.authorized.append)
    def check():
        return cmd_runtime_preflight(RID_A, str(workspace), "test:local", "host_proxy",
                                     executor=engine, _host_authority=owner)

    report = check()
    assert report["spec"]["network"] == "host_proxy" and report["can_start"], report
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote.invalid")
    denied = check()
    assert not denied["can_start"]
    assert any(c["id"] == "network" and c["status"] == "fail" for c in denied["checks"])
    assert not engine.authorized and not engine.containers


def test_managed_commands_roundtrip_only_the_selected_runtime(local, short_data_root):
    from aisc.cli.commands import runtime as cli

    workspace, _, engine = local
    config = workspace / ".aisc"
    config.mkdir()
    (config / "config.json").write_text('{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
    revoked = []
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None,
        lambda identity: revoked.append(identity) is None,
    )
    args = dict(workspace=str(workspace), runtime_id=RID_A, executor=engine)
    managed = dict(**args, _host_authority=owner)
    result = cli.cmd_runtime_start(**managed, image="test:local", network="host_proxy")
    assert result["ready"] and result["config"]["network"] == "host_proxy"
    snapshot = cli.cmd_runtime_inspect(**args)
    assert snapshot["config"]["network"] == "host_proxy"
    assert snapshot["container_id"] == result["container_id"] == engine.authorized[0]["container_id"]
    with pytest.raises(runtime.CliError):
        cli.cmd_runtime_stop(**args)
    assert cli.cmd_runtime_stop(**managed)["state"] == "stopped"
    assert revoked == engine.authorized
    with pytest.raises(runtime.CliError):
        cli.cmd_runtime_restart(**args)
    fresh = cli.cmd_runtime_restart(**managed)
    assert fresh["state"] == "running" and fresh["config"]["network"] == "host_proxy"
    assert fresh["container_id"] != result["container_id"]
    assert cli.cmd_runtime_remove(**managed, force=True)["state"] == "not_found"
    assert revoked[-1] == engine.authorized[1] and not engine.containers


def test_host_reuse_revalidates_same_container_before_reporting_ready(local):
    workspace, registry, engine = local
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, lambda _: True,
    )
    first = start(local, owner)
    again = start(local, owner)
    assert again.ready and again.reused and again.container_id == first.container_id
    assert len(engine.authorized) == 2 and engine.authorized[0] == engine.authorized[1]
    denied = runtime.HostRuntimeAuthority(lambda _: False, lambda _: True)
    with pytest.raises(runtime.CliError):
        start(local, denied)
    assert not engine.removed


def test_reconcile_does_not_recycle_an_associated_host_without_revocation(local, short_data_root):
    from aisc.application.workspace_reconcile import reconcile_workspace

    workspace, registry, engine = local
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, lambda _: True,
    )
    first = start(local, owner)
    outcome = reconcile_workspace(str(workspace), "test", engine, registry)
    assert not outcome["can_proceed"] and not outcome["cleanup"]["attempted"]
    assert first.container_name in engine.containers


def test_host_readback_does_not_trust_a_replaced_runtime(local):
    _, registry, engine = local
    owner = runtime.HostRuntimeAuthority(
        lambda identity: engine.authorized.append(identity) is None, lambda _: True,
    )
    first = start(local, owner)
    engine.containers[first.container_name]["container_id"] = "c" * 64
    observation = runtime.inspect_runtime(RID_A, engine, registry)
    assert observation.stale and observation.state == "unknown"
    assert observation.network == "host_proxy"
