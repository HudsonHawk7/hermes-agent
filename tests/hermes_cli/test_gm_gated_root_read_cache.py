"""Every config read applies the GM gate, so the root gate list must not re-open config.yaml.

While a publish renames a file into place, any reader holding it open without
FILE_SHARE_DELETE makes Windows refuse the rename (WinError 5). The gateway's change
watcher re-reads config.yaml several times a second, and each of those reads applied this
gate by opening and parsing the ROOT config.yaml again. One parse per change keeps the
reader's handle off that file almost always.
"""

from __future__ import annotations

import builtins

import pytest


@pytest.fixture
def root_home(tmp_path, monkeypatch):
    """A root Hermes home with a gate list, isolated from the real one."""
    home = tmp_path / "root-home"
    home.mkdir()
    (home / "config.yaml").write_text("models:\n  gm_gated:\n    - first-model\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    from hermes_cli import gm_gated_models

    monkeypatch.setattr(gm_gated_models, "_ROOT_GATE_CACHE", None)
    return home


def _count_opens(monkeypatch, path):
    """Count every read of *path* for the duration of the test."""
    opens = {"n": 0}
    real_open = builtins.open

    def counting_open(file, *args, **kwargs):
        if str(file) == str(path):
            opens["n"] += 1
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", counting_open)
    return opens


def test_the_root_gate_list_is_read_once_per_change(root_home, monkeypatch):
    from hermes_cli import gm_gated_models

    config_path = root_home / "config.yaml"
    opens = _count_opens(monkeypatch, config_path)

    for _ in range(50):
        assert gm_gated_models._install_root_gate_config()["models"]["gm_gated"] == ["first-model"]
    assert opens["n"] == 1, "50 gate checks must not open the root config 50 times"

    config_path.write_text("models:\n  gm_gated:\n    - second-model\n", encoding="utf-8")
    assert gm_gated_models._install_root_gate_config()["models"]["gm_gated"] == ["second-model"]
    assert opens["n"] == 2, "a real change is read on the next check"


def test_a_cached_list_serves_repeated_checks_without_a_read(root_home, monkeypatch):
    from hermes_cli import gm_gated_models

    opens = _count_opens(monkeypatch, root_home / "config.yaml")
    first = gm_gated_models._install_root_gate_config()
    second = gm_gated_models._install_root_gate_config()

    assert first["models"]["gm_gated"] == ["first-model"]
    assert second == first
    assert opens["n"] == 1


def test_a_missing_root_config_is_still_empty_and_reads_nothing(tmp_path, monkeypatch):
    from hermes_cli import gm_gated_models

    home = tmp_path / "empty-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(gm_gated_models, "_ROOT_GATE_CACHE", None)
    opens = _count_opens(monkeypatch, home / "config.yaml")

    assert gm_gated_models._install_root_gate_config() == {}
    assert opens["n"] == 0


def test_an_unparseable_root_config_still_refuses_the_gate(root_home, monkeypatch):
    from hermes_cli import gm_gated_models

    (root_home / "config.yaml").write_text("models: [unclosed\n", encoding="utf-8")
    monkeypatch.setattr(gm_gated_models, "_ROOT_GATE_CACHE", None)
    monkeypatch.setattr(gm_gated_models, "_unreadable_logged", False)

    with pytest.raises(gm_gated_models.GateListUnreadable):
        gm_gated_models._install_root_gate_config()
