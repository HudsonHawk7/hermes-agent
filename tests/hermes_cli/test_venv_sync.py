"""venv_sync must work on trees where the venv does not exist yet.

It is the stdlib-only-at-import pre-venv entry point: the installers call
it on a fresh clone before any dependency is importable, and post_update
calls it after a tree swap when the venv is not trustworthy. Its
behaviour is driven through PM's public client; package resolution and
publication belong to PM, not this CLI entry point.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from hermes_cli import venv_sync

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_bare(snippet: str) -> subprocess.CompletedProcess:
    program = f"import sys\nsys.path.insert(0, {str(REPO_ROOT)!r})\n" + textwrap.dedent(snippet)
    return subprocess.run([sys.executable, '-I', '-S', '-c', program],
                          capture_output=True, text=True, cwd=REPO_ROOT, timeout=120, check=False)


def test_bare_import_and_passive_paths(tmp_path):
    result = _run_bare(f"""
        from pathlib import Path
        from hermes_cli import venv_sync
        assert 'pm' not in sys.modules
        root = Path({str(tmp_path)!r})
        assert venv_sync.sync(root, check=True)['state'] == 'failed'
        (root / 'install-stamp.json').write_text('{{"updateMechanism":"external"}}')
        assert venv_sync.sync(root) == {{'state': 'sealed', 'ok': True}}
        assert venv_sync.prepare_launch(root, []) is None
        assert 'pm.install' not in sys.modules
    """)
    assert result.returncode == 0, result.stderr


def test_bare_harness_rejects_third_party_import():
    result = _run_bare('import requests')
    assert result.returncode != 0 and 'ModuleNotFoundError' in result.stderr


def _checkout(tmp_path: Path, name: str = "co") -> Path:
    root = tmp_path / name
    (root / ".git").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='x'\n")
    (root / "uv.lock").write_text("lock-v1\n")
    return root


def _wire_pm(monkeypatch, *, current=False, error=None, seen=None):
    import pm

    calls = []

    def is_current(*, project_root, extras=None):
        if seen is not None:
            seen.append(("current", extras))
        return current

    monkeypatch.setattr(pm, "venv_is_current", is_current)

    # A tree without PM facts also carries its old venv's extras (the first sync).
    def sync(extras=None, *, explicit, project_root, evict_incompatible_plugins, **carried):
        assert evict_incompatible_plugins, "an update sync must disable misfit plugins, not fail"
        calls.append((project_root, explicit))
        if seen is not None:
            seen.append(("sync", extras, carried))
        if error:
            raise pm.InstallError("venv", error)

    monkeypatch.setattr(pm, "sync_venv", sync)
    return calls


class TestCheckoutSync:
    @pytest.mark.parametrize("foreign", [False, True])
    def test_each_root_uses_the_public_pm_transaction(self, tmp_path, monkeypatch, foreign):
        root = _checkout(tmp_path)
        monkeypatch.setattr(venv_sync, "_project_root", lambda: root)
        calls = _wire_pm(monkeypatch)
        assert venv_sync.sync(root if foreign else None) == {"state": "synced", "ok": True}
        assert calls == [(root, True)]


    def test_check_is_passive(self, tmp_path, monkeypatch):
        root = _checkout(tmp_path)
        calls = _wire_pm(monkeypatch)
        before = set(tmp_path.rglob("*"))
        assert venv_sync.sync(root, check=True) == {"state": "would-sync", "ok": True}
        assert calls == []
        assert set(tmp_path.rglob("*")) == before

    def test_a_failed_sync_is_reported_and_retried(self, tmp_path, monkeypatch):
        root = _checkout(tmp_path)
        calls = _wire_pm(monkeypatch, error="resolution failed")
        for _ in range(2):
            out = venv_sync.sync(root)
            assert out["state"] == "failed" and not out["ok"]
            assert "resolution failed" in out["detail"]
        assert calls == [(root, True), (root, True)]


def _declaring(tmp_path: Path, name: str, *extras: str) -> Path:
    root = _checkout(tmp_path, name)
    table = "".join(f"{extra} = []\n" for extra in extras)
    (root / "pyproject.toml").write_text(f"[project]\nname='x'\n\n[project.optional-dependencies]\n{table}")
    return root


def _record_selection(source: Path, extras: list[str], *, declined: tuple[str, ...] = ()) -> None:
    """What PM leaves at an install it synced: the ``venv`` row of its facts, and its declines."""
    from pm.environments import runtime_facts_path
    from pm.extras import record_declined_extras
    from pm.lock import SCHEMA

    path = runtime_facts_path(source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": SCHEMA, "packages": {"venv": {"stamp": "s", "extras": extras}}}),
                    encoding="utf-8")
    if declined:
        record_declined_extras(add=declined, project_root=source)


class TestCarryFrom:
    """A new A/B slot takes over from the running one (``hermes jump prepare --carry-from``). On 12/3
    slot B came up with ``all`` alone, without slot A's local STT, TTS and Anthropic SDK extras."""

    def test_a_new_slot_keeps_the_running_selection_as_an_update_in_place_would(self, tmp_path, monkeypatch):
        from pm.extras import declined_extras

        source = _declaring(tmp_path, "A", "all", "stt-whisper", "kittentts", "piper", "hindsight")
        root = _declaring(tmp_path, "B", "all", "stt-whisper", "kittentts", "piper")
        # hindsight: the new tree no longer declares it. piper: the user dropped it at A.
        _record_selection(source, ["all", "hindsight", "kittentts", "piper", "stt_whisper"], declined=("piper",))
        seen = []
        _wire_pm(monkeypatch, seen=seen)

        assert venv_sync.sync(root, carry_from=source) == {"state": "synced", "ok": True}

        kept = ["all", "kittentts", "stt_whisper"]  # PEP 685 match, the recorded spelling reaches uv
        assert seen == [("current", kept), ("sync", kept, {"automatic": kept, "carried": None})]
        assert declined_extras(root) == frozenset({"piper"}), "B must keep declining what A declined"

    def test_what_the_running_generation_holds_beyond_its_record_is_carried_and_may_be_left_out(
            self, tmp_path, monkeypatch):
        import pm.extras

        source = _declaring(tmp_path, "A", "all", "edge-tts", "hindsight")
        root = _declaring(tmp_path, "B", "all", "edge-tts")
        _record_selection(source, ["all"])
        held = {str(source): ["all", "edge_tts", "hindsight"]}  # already recorded / spelt apart / undeclared
        monkeypatch.setattr(pm.extras, "committed_generation_extras", lambda project_root: held.get(str(project_root), []))
        seen = []
        _wire_pm(monkeypatch, seen=seen)

        assert venv_sync.sync(root, carry_from=source)["state"] == "synced"

        assert seen[-1] == ("sync", ["all", "edge_tts"], {"automatic": ["all", "edge_tts"], "carried": ["edge_tts"]})

    def test_with_nothing_recorded_at_the_running_install_the_slot_selects_as_it_always_did(self, tmp_path, monkeypatch):
        source = _checkout(tmp_path, "A")
        root = _checkout(tmp_path, "B")
        seen = []
        _wire_pm(monkeypatch, seen=seen)

        assert venv_sync.sync(root, carry_from=source)["state"] == "synced"

        assert seen == [("current", None), ("sync", ["all"], {"automatic": None, "carried": None})]

    def test_a_damaged_record_at_the_running_install_fails_and_builds_nothing(self, tmp_path, monkeypatch):
        from pm.environments import runtime_facts_path

        source = _checkout(tmp_path, "A")
        root = _checkout(tmp_path, "B")
        runtime_facts_path(source).parent.mkdir(parents=True, exist_ok=True)
        runtime_facts_path(source).write_text("{not json", encoding="utf-8")
        calls = _wire_pm(monkeypatch)

        out = venv_sync.sync(root, carry_from=source)

        assert out["state"] == "failed" and not out["ok"]
        assert "cannot read recorded package state" in out["detail"] and str(runtime_facts_path(source)) in out["detail"]
        assert calls == []

    def test_check_is_passive_and_reports_a_decline_it_would_copy(self, tmp_path, monkeypatch):
        from pm.extras import declined_extras_path

        source = _declaring(tmp_path, "A", "all", "piper")
        root = _declaring(tmp_path, "B", "all", "piper")
        _record_selection(source, ["all"], declined=("piper",))
        calls = _wire_pm(monkeypatch, current=True)

        assert venv_sync.sync(root, check=True, carry_from=source) == {"state": "would-sync", "ok": True}

        assert calls == [] and not declined_extras_path(root).exists()

    def test_the_cli_takes_the_install_to_carry_from(self, tmp_path, monkeypatch):
        got = {}
        monkeypatch.setattr(venv_sync, "sync", lambda root, *, check, carry_from: got.update(
            root=root, carry_from=carry_from) or {"state": "synced", "ok": True})

        assert venv_sync.main(["--project-root", str(tmp_path / "B"), "--carry-from", str(tmp_path / "A")]) == 0

        assert got == {"root": tmp_path / "B", "carry_from": tmp_path / "A"}


class TestSealedTrees:
    def test_a_sealed_tree_is_a_clean_noop(self, tmp_path, monkeypatch):
        """The desktop payload and nix bundle must not fail, must not sync."""
        root = tmp_path / "sealed"
        root.mkdir()
        (root / "install-stamp.json").write_text(
            json.dumps({"commit": "abc123", "payload": "full", "updateMechanism": "electron-updater"})
        )
        calls = _wire_pm(monkeypatch)

        out = venv_sync.sync(root)

        assert out == {"state": "sealed", "ok": True}
        assert calls == []

    def test_a_dev_tree_with_both_stamp_and_git_is_a_checkout(
        self, tmp_path, monkeypatch
    ):
        root = _checkout(tmp_path)
        (root / "install-stamp.json").write_text(
            json.dumps({"commit": "abc", "updateMechanism": "electron-updater"})
        )
        _wire_pm(monkeypatch)

        assert venv_sync.sync(root)["state"] == "synced"

    def test_a_stamp_without_update_mechanism_is_a_build_lane_bug(self, tmp_path):
        root = tmp_path / "sealed"
        root.mkdir()
        (root / "install-stamp.json").write_text(json.dumps({"commit": "abc"}))
        with pytest.raises(RuntimeError, match="updateMechanism"):
            venv_sync.sync(root)


class TestCliContract:
    def test_json_output_and_exit_codes(self, tmp_path):
        """post_update and the installers read exactly this."""
        root = tmp_path / "sealed"
        root.mkdir()
        (root / "install-stamp.json").write_text(
            json.dumps({"commit": "x", "updateMechanism": "electron-updater"})
        )

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "hermes_cli.venv_sync",
                "--project-root",
                str(root),
                "--json",
            ],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )

        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout) == {"state": "sealed", "ok": True}

    def test_failure_exits_nonzero(self, tmp_path):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "hermes_cli.venv_sync",
                "--project-root",
                str(tmp_path),  # empty dir: no pyproject, no stamp
                "--json",
            ],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )

        assert proc.returncode == 1
        assert json.loads(proc.stdout)["state"] == "failed"
