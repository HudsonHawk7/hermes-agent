"""The whole-tree guards keep a grandfather list: history passes, a new finding fails.

The pre-push hook escalates these guards to a whole-tree run once a push touches more than
500 Python files (a carry catch-up merge always does), so a guard that is red on the tree's
own history makes that push impossible. ``scripts/check_baseline.py`` is the shared ratchet:
findings recorded per file and per rule are grandfathered, anything new fails, and the list
is only ever produced by the guard's own ``--write-baseline``.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

# One finding each, in the shape the real tree's history has.
FOOTGUN_FINDING = 'def load(path):\n    return path.read_text(encoding="utf-8")\n'
WRITER_FINDING = 'def save(home, cfg):\n    (home / "config.yaml").write_text(yaml.safe_dump(cfg))\n'
READER_FINDING = 'def sync(root):\n    src = root / "config.yaml"\n    if src.is_file():\n        return src\n'


def _load(module_name: str, filename: str):
    spec = importlib.util.spec_from_file_location(module_name, REPO / "scripts" / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def helpers():
    return _load("guard_baseline_helpers", "check_baseline.py")


@pytest.fixture(scope="module")
def footguns():
    return _load("baseline_footguns", "check-windows-footguns.py")


@pytest.fixture(scope="module")
def writers():
    return _load("baseline_writers", "check_config_yaml_writers.py")


@pytest.fixture(scope="module")
def readers():
    return _load("baseline_readers", "check_config_yaml_readers.py")


def _tree(tmp_path: Path, module, name: str) -> Path:
    """A repo whose default scan trees all exist, with *name* ready to hold the fixture."""
    repo = tmp_path / "repo"
    trees = getattr(module, "DEFAULT_TREES", None) or module.ALL_ROOTS
    for tree in trees:
        target = repo / tree
        if tree.endswith(".py"):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        else:
            target.mkdir(parents=True, exist_ok=True)
    (repo / "scripts").mkdir(parents=True, exist_ok=True)
    module_file = repo / name
    module_file.parent.mkdir(parents=True, exist_ok=True)
    module_file.write_text("", encoding="utf-8")
    return repo


# --- the shared ratchet -------------------------------------------------------------------


def test_read_rejects_a_hand_rolled_file(helpers, tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"grandfathered": {"a.py": {"rule": 1}}}), encoding="utf-8")
    with pytest.raises(helpers.BaselineError, match="not a version 1 baseline"):
        helpers.read(path)
    path.write_text(json.dumps({"version": 1, "grandfathered": {"a.py": {"rule": 0}}}), encoding="utf-8")
    with pytest.raises(helpers.BaselineError, match="positive whole number"):
        helpers.read(path)


def test_a_missing_baseline_does_not_forgive_anything(helpers, tmp_path):
    with pytest.raises(helpers.BaselineError, match="missing"):
        helpers.read(tmp_path / "nowhere.json")


def test_judge_fails_on_more_than_the_list_and_advises_on_less(helpers):
    current = {("a.py", "r"): 3, ("b.py", "r"): 1}
    baseline = {("a.py", "r"): 1, ("b.py", "r"): 2}
    rc, regressed, advisories = helpers.judge(current, baseline, strict_baseline=False, tool="t")
    assert rc == 1
    assert regressed == [("a.py", "r", 3, 1)]
    assert any("b.py: r baseline 2, now 1" in line for line in advisories)
    # A fix that the list still overstates is progress, not a regression...
    rc, _, _ = helpers.judge({("b.py", "r"): 1}, baseline, strict_baseline=False, tool="t")
    assert rc == 0
    # ...unless the run asked for the list to be exact.
    rc, _, _ = helpers.judge({("b.py", "r"): 1}, baseline, strict_baseline=True, tool="t")
    assert rc == 1


# --- footguns -----------------------------------------------------------------------------


def test_footguns_grandfather_history_and_fail_on_new(footguns, tmp_path, monkeypatch):
    repo = _tree(tmp_path, footguns, "hermes_cli/mod.py")
    monkeypatch.setattr(footguns, "REPO_ROOT", repo)
    monkeypatch.setattr(
        footguns, "BASELINE_PATH", repo / "scripts" / "windows_footguns_baseline.json")
    module_file = repo / "hermes_cli" / "mod.py"
    module_file.write_text(FOOTGUN_FINDING, encoding="utf-8")

    # Nothing recorded yet: the finding is reported.
    rc, output = footguns.run_all(root=repo)
    assert rc == 1 and "hermes_cli/mod.py" in output

    # The guard's own regenerate command freezes it, and the tree then passes.
    assert footguns.write_baseline(footguns.BASELINE_PATH, root=repo) == 0
    recorded = json.loads((repo / "scripts" / "windows_footguns_baseline.json").read_text(encoding="utf-8"))
    assert recorded["grandfathered"]["hermes_cli/mod.py"] == {
        "read with encoding='utf-8' (BOM-intolerant — use 'utf-8-sig')": 1}
    rc, output = footguns.run_all(root=repo)
    assert rc == 0 and "1 grandfathered" in output

    # A second finding of the same rule in the same file is new.
    module_file.write_text(FOOTGUN_FINDING * 2, encoding="utf-8")
    rc, output = footguns.run_all(root=repo)
    assert rc == 1 and "hermes_cli/mod.py [read with encoding" in output

    # So is a finding in a file the list never mentioned.
    module_file.write_text(FOOTGUN_FINDING, encoding="utf-8")
    (repo / "hermes_cli" / "other.py").write_text(FOOTGUN_FINDING, encoding="utf-8")
    rc, output = footguns.run_all(root=repo)
    assert rc == 1 and "hermes_cli/other.py [read with encoding" in output


def test_footgun_explicit_paths_judge_against_the_same_list(footguns, tmp_path, monkeypatch):
    repo = _tree(tmp_path, footguns, "hermes_cli/mod.py")
    monkeypatch.setattr(footguns, "REPO_ROOT", repo)
    monkeypatch.setattr(
        footguns, "BASELINE_PATH", repo / "scripts" / "windows_footguns_baseline.json")
    module_file = repo / "hermes_cli" / "mod.py"
    module_file.write_text(FOOTGUN_FINDING, encoding="utf-8")
    footguns.write_baseline(footguns.BASELINE_PATH, root=repo)
    baseline = footguns.check_baseline.read(footguns.BASELINE_PATH)
    rc, output = footguns._scan_and_format([module_file], root=repo, baseline=baseline)
    assert rc == 0 and "1 grandfathered" in output


def test_the_footgun_regenerate_command_is_advertised(footguns):
    args = footguns.parse_args(["--all", "--write-baseline"])
    assert args.all and args.write_baseline
    assert footguns.parse_args(["--all"]).write_baseline is False
    assert footguns.parse_args(["--all", "--no-baseline"]).no_baseline is True
    assert "--write-baseline" in footguns.__doc__


# --- config writers -----------------------------------------------------------------------


def test_config_writers_grandfather_history_and_fail_on_new(writers, tmp_path, monkeypatch, capsys):
    repo = _tree(tmp_path, writers, "plugins/w.py")
    monkeypatch.setattr(writers, "ROOT", repo)
    monkeypatch.setattr(writers, "BASELINE_PATH", repo / "scripts" / "config_yaml_writers_baseline.json")
    module_file = repo / "plugins" / "w.py"
    module_file.write_text(WRITER_FINDING, encoding="utf-8")

    assert writers.main([]) == 1
    assert "plugins/w.py" in capsys.readouterr().err

    assert writers.main(["--write-baseline"]) == 0
    assert writers.main([]) == 0
    assert "1 grandfathered" in capsys.readouterr().out

    module_file.write_text(WRITER_FINDING * 2, encoding="utf-8")
    assert writers.main([]) == 1
    assert "plugins/w.py" in capsys.readouterr().err

    assert writers.main(["--no-baseline"]) == 1
    assert "2 finding(s) beyond" in capsys.readouterr().err


# --- config readers -----------------------------------------------------------------------


def test_config_readers_grandfather_history_and_fail_on_new(readers, tmp_path, monkeypatch, capsys):
    repo = _tree(tmp_path, readers, "plugins/r.py")
    monkeypatch.setattr(readers, "ROOT", repo)
    monkeypatch.setattr(readers, "BASELINE_PATH", repo / "scripts" / "config_yaml_readers_baseline.json")
    module_file = repo / "plugins" / "r.py"
    module_file.write_text(READER_FINDING, encoding="utf-8")

    assert readers.main([]) == 1
    assert "plugins/r.py" in capsys.readouterr().err

    assert readers.main(["--write-baseline"]) == 0
    assert readers.main([]) == 0
    assert "1 grandfathered" in capsys.readouterr().out

    module_file.write_text(READER_FINDING + READER_FINDING.replace("src", "other"), encoding="utf-8")
    assert readers.main([]) == 1
    assert "plugins/r.py" in capsys.readouterr().err


# --- the committed lists ------------------------------------------------------------------


@pytest.mark.parametrize("name,tool", [
    ("windows_footguns_baseline.json", "check-windows-footguns.py"),
    ("config_yaml_writers_baseline.json", "check_config_yaml_writers.py"),
    ("config_yaml_readers_baseline.json", "check_config_yaml_readers.py"),
])
def test_every_committed_baseline_is_generated_by_its_guard(helpers, name, tool):
    path = REPO / "scripts" / name
    counts = helpers.read(path)
    assert counts, f"{name} grandfathers nothing: delete it or regenerate it"
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["generated_by"] == f"scripts/{tool} --write-baseline" or \
        document["generated_by"] == f"scripts/{tool} --all --write-baseline"
    # A row for a file that no longer exists is a lie about the tree.
    missing = [rel for rel, _ in counts if not (REPO / rel).exists()]
    assert missing == [], f"{name} names files that are gone: {missing[:5]}"
