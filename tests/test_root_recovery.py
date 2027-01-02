"""Windows reinstall contract, using only synthetic profiles."""
import json
import os

import pytest

from aisc.application.data_root import DataRootResolver
from aisc.domain.models import CliError

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows reinstall")


def test_cli_follows_selected_root_without_overriding_explicit_environment(tmp_path):
    home = tmp_path / "AISC"
    home.mkdir()
    custom = tmp_path / "旧数据"
    custom.mkdir()
    (custom / "config").mkdir()
    (custom / "config/history.json").write_text('{"schema_version":2,"workspaces":[]}')
    (home / "data-root.json").write_text(json.dumps({"root": str(custom)}))
    env = {"LOCALAPPDATA": str(tmp_path)}
    resolver = DataRootResolver(env)
    assert resolver.resolve_shared_root() == custom
    assert resolver.resolve(tmp_path / "workspace").root == custom
    env["AISC_DATA_ROOT"] = str(tmp_path / "explicit")
    assert resolver.resolve_shared_root() == tmp_path / "explicit"


@pytest.mark.parametrize("file,content", [
    ("data-root.json", '{"schema_version":2}'),
    ("config/history.json", '{"schema_version":3}'),
    ("config/settings.json", "broken"),
])
def test_invalid_root_is_never_used_or_modified(tmp_path, file, content):
    root = tmp_path / "AISC" / "data"
    target = root / file
    target.parent.mkdir(parents=True)
    target.write_text(content)
    with pytest.raises(CliError):
        DataRootResolver({"LOCALAPPDATA": str(tmp_path)}).resolve_shared_root()
    assert target.read_text() == content


@pytest.mark.parametrize("pointer", ["broken", "{}", '{"root":"relative"}'])
def test_bad_selection_never_falls_back(tmp_path, pointer):
    home = tmp_path / "AISC"
    home.mkdir()
    (home / "data-root.json").write_text(pointer)
    with pytest.raises(CliError):
        DataRootResolver({"LOCALAPPDATA": str(tmp_path)}).resolve_shared_root()
    assert not (home / "data").exists()


def test_unresolved_candidates_do_not_select_a_cleanup_target(tmp_path):
    home = tmp_path / "AISC"
    (home / "data" / "config").mkdir(parents=True)
    custom = tmp_path / "custom"
    (custom / "workspaces").mkdir(parents=True)
    (home / "data-root.json").write_text(json.dumps({"root": str(custom)}))
    resolver = DataRootResolver({"LOCALAPPDATA": str(tmp_path)})
    with pytest.raises(CliError):
        resolver.resolve_shared_root()

@pytest.mark.parametrize("directory", ["config", "logs", "cache"])
def test_saved_project_is_never_adopted(tmp_path, directory):
    home = tmp_path / "AISC"
    home.mkdir()
    project = tmp_path / "project"
    (project / directory).mkdir(parents=True)
    (home / "data-root.json").write_text(json.dumps({"root": str(project), "selected": True}))
    with pytest.raises(CliError):
        DataRootResolver({"LOCALAPPDATA": str(tmp_path)}).resolve_shared_root()
