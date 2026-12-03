"""The live adapter for ``hermes jump``, against real folders, real junctions and real git in a temp home.

Only subprocess launches the machine must not make are faked (``run``/``popen``); the filesystem work,
the git work and the process probes are real.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hermes_cli import jump
from hermes_cli import force_live_update as flu
from hermes_cli.jump_io import DEPS_BOOT, DESKTOP_BOOT, IMPORT_SMOKE, RESOLVE_BOOT, STAGE_BOOT, RealJumpIO, install_key
from tests.hermes_cli.jump_support import drop_links_then_rmtree, git

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="junction behaviour is Windows-specific here")


class Runner:
    """Records launches; answers by the first word of a table, exit 0 otherwise."""

    def __init__(self):
        self.calls: list[tuple[list[str], dict]] = []
        self.codes: dict[str, int] = {}

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        code = next((c for key, c in self.codes.items() if key in " ".join(map(str, argv))), 0)
        return subprocess.CompletedProcess(argv, code, "out line\n", "" if code == 0 else "it broke\n")


@pytest.fixture
def home(tmp_path):
    layout = jump.Layout(tmp_path / "home")
    for slot in jump.SLOT_NAMES:
        (layout.slot_path(slot) / "apps").mkdir(parents=True)
        (layout.slot_path(slot) / "name.txt").write_text(slot, encoding="utf-8")
    yield layout
    drop_links_then_rmtree(layout.home)


@pytest.fixture
def io(home):
    return RealJumpIO(home, run=Runner(), popen=lambda *a, **k: None, sleep=lambda s: None, config={},
                      base_python="C:/base/python.exe")


def make_home_launcher(home):
    launcher = home.home / "bin" / ("hermes.exe" if os.name == "nt" else "hermes")
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text("rem launcher", encoding="utf-8")
    return launcher


def target_name(layout) -> str:
    return Path(jump.Path(layout.junction).resolve()).name


# --- junction ------------------------------------------------------------------------------


def test_repoint_swaps_the_junction_and_never_touches_the_slots(home, io):
    jump.make_junction(home.junction, home.slot_path("A"))
    held = open(home.slot_path("A") / "name.txt", "rb")  # a running Hermes holds files open in the live slot
    try:
        io.repoint(home.slot_path("B"))
        assert target_name(home) == "B" and io.junction_target() == home.slot_path("B").resolve()
        io.repoint(home.slot_path("A"))
        assert target_name(home) == "A"
    finally:
        held.close()
    assert not (home.home / "hermes-agent.next").exists() and not (home.home / "hermes-agent.prev").exists()
    assert (home.slot_path("A") / "name.txt").read_text(encoding="utf-8") == "A"
    assert (home.slot_path("B") / "name.txt").read_text(encoding="utf-8") == "B"


def test_repoint_with_no_junction_creates_one(home, io):
    io.repoint(home.slot_path("A"))
    assert target_name(home) == "A"


def test_a_failed_swap_leaves_the_live_junction_exactly_where_it_was(home, io, monkeypatch):
    jump.make_junction(home.junction, home.slot_path("A"))
    real_rename = io.rename

    def flaky(src, dst):
        if Path(src).name == "hermes-agent.next":
            raise PermissionError("simulated swap failure")
        real_rename(src, dst)

    monkeypatch.setattr(io, "rename", flaky)
    with pytest.raises(PermissionError):
        io.repoint(home.slot_path("B"))
    assert target_name(home) == "A"
    assert not (home.home / "hermes-agent.next").exists() and not (home.home / "hermes-agent.prev").exists()


def test_repoint_refuses_a_real_folder_and_a_missing_target(home, io):
    home.junction.mkdir()
    with pytest.raises(OSError, match="real folder"):
        io.repoint(home.slot_path("A"))
    home.junction.rmdir()
    jump.make_junction(home.junction, home.slot_path("A"))
    with pytest.raises(OSError, match="not a folder"):
        io.repoint(home.slots_root / "nope")
    assert target_name(home) == "A", "no new junction means the live one is untouched"


def test_remove_junction_never_deletes_the_target(home, io):
    jump.make_junction(home.junction, home.slot_path("A"))
    io.remove_junction()
    assert not home.junction.exists() and (home.slot_path("A") / "name.txt").is_file()


# --- desktop plugins -----------------------------------------------------------------------


def write_plugins(folder: Path, text: str) -> None:
    (folder / "demo").mkdir(parents=True)
    (folder / "demo" / "plugin.js").write_text(text, encoding="utf-8")


def read_plugin(folder: Path) -> str:
    return (folder / "demo" / "plugin.js").read_text(encoding="utf-8")


def test_desktop_plugins_swap_in_from_next_and_restore(home, io):
    write_plugins(home.desktop_plugins, "old")
    write_plugins(home.desktop_plugins_next, "new")
    assert io.swap_desktop_plugins("switch") is True
    assert read_plugin(home.desktop_plugins) == "new" and read_plugin(home.desktop_plugins_prev) == "old"
    assert not home.desktop_plugins_next.exists()
    io.restore_desktop_plugins()
    assert read_plugin(home.desktop_plugins) == "old" and read_plugin(home.desktop_plugins_next) == "new"
    assert not home.desktop_plugins_prev.exists()


def test_back_swaps_the_previous_plugins_in_and_restore_toggles_them_back(home, io):
    write_plugins(home.desktop_plugins, "newer")
    write_plugins(home.desktop_plugins_prev, "older")
    assert io.swap_desktop_plugins("switch") is False, "no next staged and not a back: nothing to swap"
    assert io.swap_desktop_plugins("back") is True
    assert read_plugin(home.desktop_plugins) == "older" and read_plugin(home.desktop_plugins_prev) == "newer"
    io.restore_desktop_plugins()
    assert read_plugin(home.desktop_plugins) == "newer" and read_plugin(home.desktop_plugins_prev) == "older"


def test_desktop_plugins_swap_with_no_current_folder(home, io):
    write_plugins(home.desktop_plugins_next, "new")
    assert io.swap_desktop_plugins("switch") is True
    assert read_plugin(home.desktop_plugins) == "new" and not home.desktop_plugins_prev.exists()
    io.restore_desktop_plugins()
    assert read_plugin(home.desktop_plugins_next) == "new" and not home.desktop_plugins.exists()


def test_staging_seeds_next_from_the_live_folder_and_never_writes_the_live_one(home, io):
    write_plugins(home.desktop_plugins, "live")
    write_plugins(home.desktop_plugins_next, "stale staging from an older prepare")
    result = io.stage_desktop_plugins("B")
    assert result.ok
    assert read_plugin(home.desktop_plugins_next) == "live" and read_plugin(home.desktop_plugins) == "live"
    argv, kwargs = io.run.calls[-1]
    assert argv[1:3] == ["-c", STAGE_BOOT] and argv[3:] == [str(home.slot_path("B")), str(home.home),
                                                           str(home.desktop_plugins_next)]
    assert kwargs["cwd"] == str(home.slot_path("B"))


# --- commands ------------------------------------------------------------------------------


def test_default_commands_name_the_slot_and_never_the_active_one(home, io):
    make_home_launcher(home)
    deps = io.commands("python_deps", "B")
    assert deps == [(["C:/base/python.exe", "-I", "-c", DEPS_BOOT, str(home.slot_path("B")),
                      str(home.slot_path("B"))], str(home.slot_path("B")))]
    launcher = str(home.slot_path("B") / ".hermes" / "bin" / "hermes.exe")
    assert io.commands("check_version", "B")[0][0] == [launcher, "--version"]
    assert io.commands("check_plugins", "B")[0][0] == [launcher, "plugins", "list"]
    smoke = io.commands("check_gateway_import", "B")[0]
    assert smoke[0][1:] == ["-c", IMPORT_SMOKE] and smoke[1] == str(home.slot_path("B"))
    steps = io.commands("desktop", "B")
    assert steps == [(["out line", "-c", DESKTOP_BOOT, str(home.slot_path("B"))], str(home.slot_path("B")))]
    for name in ("pause", "resume", "gateway_stop"):
        assert io.commands(name)[0][0][0] == str(io.home_launcher())
    assert io.commands("pause")[0][0][1:] == ["pause", "--reason", flu.PAUSE_REASON]
    for name in ("python_deps", "desktop", "check_version", "stage_plugins"):
        for argv, cwd in io.commands(name, "B"):
            assert str(home.slot_path("A")) not in " ".join(argv) + cwd


# The marker inside the interface query the adapter launches; a pin below keeps it equal to DEPS_HELP.
HELP_MARK = "main(['--help'])"


def write_pm(layout, slot: str, text: str = "# pm\n") -> None:
    """A slot's ``pm`` package, the thing both checkouts must agree on before one may sync the other."""
    pm = layout.slot_path(slot) / "pm"
    pm.mkdir(parents=True, exist_ok=True)
    (pm / "__init__.py").write_text(text, encoding="utf-8")


class InterfaceRunner(Runner):
    """Records launches and answers the venv_sync interface query as a checkout of a given age would."""

    def __init__(self, accepts_carry_from: bool = True):
        super().__init__()
        self.accepts_carry_from = accepts_carry_from

    def __call__(self, argv, **kwargs):
        if HELP_MARK in " ".join(map(str, argv)):
            self.calls.append((list(argv), kwargs))
            usage = "usage: hermes_cli.venv_sync [--project-root P] [--carry-from C]\n" if self.accepts_carry_from \
                else "usage: hermes_cli.venv_sync [--project-root P] [--check]\n"
            return subprocess.CompletedProcess(argv, 0, usage, "")
        return super().__call__(argv, **kwargs)


def real_io(layout, run, python: str = "C:/base/python.exe"):
    return RealJumpIO(layout, run=run, popen=lambda *a, **k: None, sleep=lambda s: None, config={},
                      base_python=python)


def test_python_deps_names_the_running_slot_so_the_new_slot_keeps_its_dependency_selection(home):
    # 12/3 pre-flight: slot B came up with `all` alone, without slot A's local STT, TTS and SDK extras.
    write_pm(home, "A")
    write_pm(home, "B")
    io = real_io(home, InterfaceRunner(accepts_carry_from=True))
    jump.make_junction(home.junction, home.slot_path("A"))
    ((argv, cwd),) = io.commands("python_deps", "B")
    running = str(io.junction_target())
    assert argv == ["C:/base/python.exe", "-I", "-c", DEPS_BOOT, str(home.slot_path("B")),
                    str(home.slot_path("B")), "--carry-from", running]
    assert io.junction_target().name == "A" and cwd == str(home.slot_path("B"))


def test_python_deps_runs_the_running_installs_sync_when_the_slot_predates_carry_from(home):
    # 12/3 03:52: slot A's own venv_sync exited 2 on `--carry-from`, leaving A NOT READY. With both pm trees
    # identical the running install's sync carries the selection instead, into slot A's project root.
    write_pm(home, "A")
    write_pm(home, "B")
    io = real_io(home, InterfaceRunner(accepts_carry_from=False))
    jump.make_junction(home.junction, home.slot_path("B"))
    ((argv, cwd),) = io.commands("python_deps", "A")
    running = str(io.junction_target())
    assert argv == ["C:/base/python.exe", "-I", "-c", DEPS_BOOT, running,
                    str(home.slot_path("A")), "--carry-from", running]
    assert cwd == str(home.slot_path("A")), "the environment synced is the slot's, not the running install's"


def test_python_deps_refuses_by_name_when_a_predating_slot_shares_no_pm_tree_with_the_running_install(home):
    write_pm(home, "A", "# pm, older rules\n")
    write_pm(home, "B", "# pm, newer rules\n")
    io = real_io(home, InterfaceRunner(accepts_carry_from=False))
    jump.make_junction(home.junction, home.slot_path("B"))
    with pytest.raises(jump.JumpRefused, match="predates --carry-from"):
        io.commands("python_deps", "A")


def test_python_deps_refuses_a_predating_slot_with_no_pm_tree_to_compare(home):
    write_pm(home, "B")
    io = real_io(home, InterfaceRunner(accepts_carry_from=False))
    jump.make_junction(home.junction, home.slot_path("B"))
    with pytest.raises(jump.JumpRefused, match="predates --carry-from"):
        io.commands("python_deps", "A")


def test_python_deps_carries_nothing_without_a_running_slot_or_into_the_running_slot_itself(home, io):
    slot = str(home.slot_path("B"))
    assert io.commands("python_deps", "B")[0][0][4:] == [slot, slot]
    jump.make_junction(home.junction, home.slot_path("B"))
    assert io.commands("python_deps", "B")[0][0][4:] == [slot, slot]


def test_the_deps_boot_syncs_the_project_root_named_second_using_the_code_named_first(tmp_path):
    code = tmp_path / "running"
    (code / "hermes_cli").mkdir(parents=True)
    (code / "hermes_cli" / "__init__.py").write_text("", encoding="utf-8")
    (code / "hermes_cli" / "venv_sync.py").write_text(
        "import json\n\ndef main(argv):\n    print(json.dumps(argv))\n    return 0\n", encoding="utf-8")
    slot = tmp_path / "slots" / "A"
    slot.mkdir(parents=True)
    proc = subprocess.run([sys.executable, "-I", "-c", DEPS_BOOT, str(code), str(slot),
                           "--carry-from", "C:/h/slots/B"],
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == ["--project-root", str(slot), "--carry-from", "C:/h/slots/B"]


def test_the_carry_probe_reads_the_checkouts_real_interface(tmp_path):
    from hermes_cli.jump_io import DEPS_HELP

    assert HELP_MARK in DEPS_HELP, "the fake runner keys on the real query"

    def run(argv, **kwargs):
        return subprocess.run([str(a) for a in argv], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=kwargs.get("cwd"), env=kwargs.get("env"), timeout=60,
                              check=False)

    def checkout(name: str, body: str) -> Path:
        root = tmp_path / name
        (root / "hermes_cli").mkdir(parents=True)
        (root / "hermes_cli" / "__init__.py").write_text("", encoding="utf-8")
        (root / "hermes_cli" / "venv_sync.py").write_text(body, encoding="utf-8")
        return root

    modern = checkout("modern", "import argparse\n\ndef main(argv=None):\n"
                                "    p = argparse.ArgumentParser()\n"
                                "    p.add_argument('--carry-from', default=None)\n"
                                "    p.parse_args(argv)\n    return 0\n")
    older = checkout("older", "import argparse\n\ndef main(argv=None):\n"
                              "    p = argparse.ArgumentParser()\n"
                              "    p.parse_args(argv)\n    return 0\n")
    broken = checkout("broken", "raise ImportError('old tree cannot import pm')\n")
    io = real_io(jump.Layout(tmp_path / "probe-home"), run, python=sys.executable)
    assert io.accepts_carry_from(modern) is True
    assert io.accepts_carry_from(older) is False
    assert io.accepts_carry_from(broken) is False



def test_the_gateway_proof_allows_a_cold_boot_not_only_the_health_budget(home, monkeypatch):
    # 12/3 live: restart CLI plus 21 profiles took ~118 s to answer /health, past the 90 s budget.
    clock = [datetime(2026, 12, 3, tzinfo=UTC)]
    waited = []

    def sleep(seconds):
        waited.append(seconds)
        clock[0] += timedelta(seconds=seconds)

    io = RealJumpIO(home, run=Runner(), sleep=sleep, now=lambda: clock[0], config={"health_url": "http://h/health"},
                    base_python="py")
    monkeypatch.setattr(flu, "health_status", lambda url: 503)

    result = io.prove_gateway(None, "a" * 40)

    assert not result.ok and "gateway /health is 503" in result.line
    assert sum(waited) == flu.BOOT_BUDGET_SECONDS + flu.HEALTH_BUDGET_SECONDS
    configured = RealJumpIO(home, run=Runner(), sleep=sleep, now=lambda: clock[0],
                            config={"health_url": "http://h/health", "budgets": {"health_seconds": 5}}, base_python="py")
    waited.clear()
    configured.prove_gateway(None, "a" * 40)
    assert sum(waited) == 5


def test_a_config_override_replaces_a_default_and_substitutes_placeholders(home):
    config = {"commands": {"python_deps": [{"argv": ["tool", "{slot}", "{sha}", "{slot_name}", "{home}"], "cwd": "{home}"}]}}
    io = RealJumpIO(home, run=Runner(), config=config, base_python="py")
    ((argv, cwd),) = io.commands("python_deps", "B", "abc123")
    assert argv == ["tool", str(home.slot_path("B")), "abc123", "B", str(home.home)] and cwd == str(home.home)


def test_the_config_file_is_read_from_the_slots_folder(home):
    home.config_path.write_text(json.dumps({"commands": {"pause": [["x"]]}}), encoding="utf-8")
    assert RealJumpIO(home, run=Runner()).commands("pause")[0][0] == ["x"]
    home.config_path.write_text("{nope", encoding="utf-8")
    with pytest.raises(jump.JumpRefused, match="unreadable"):
        RealJumpIO(home, run=Runner())


@pytest.mark.parametrize("name, tail", [
    ("pause", ["pause", "--reason", flu.PAUSE_REASON]),
    ("resume", ["resume"]),
    ("gateway_stop", ["gateway", "stop"]),
    ("gateway_stop_now", ["gateway", "stop", "--yes"]),
])
def test_quiet_window_and_gateway_stop_go_through_the_home_launcher_outside_every_slot(home, io, name, tail):
    make_home_launcher(home)
    argv = io.commands(name)[0][0]
    launcher = home.home / "bin" / ("hermes.exe" if os.name == "nt" else "hermes")
    assert argv[0] == str(launcher), "the launcher that reaches the code through the junction, not a slot's own"
    assert argv[-len(tail):] == tail
    assert not any(slot_path in Path(argv[0]).parents for slot_path in (home.slot_path("A"), home.slot_path("B"), home.junction))


def test_the_default_stop_lets_the_gateway_guard_refuse_and_only_the_now_variant_interrupts(home, io):
    make_home_launcher(home)
    assert "--yes" not in io.commands("gateway_stop")[0][0]
    assert io.commands("gateway_stop_now")[0][0][-1] == "--yes"
    override = RealJumpIO(home, run=Runner(), config={"commands": {"gateway_stop": [["stand-in", "stop"]]}})
    assert override.commands("gateway_stop_now") == override.commands("gateway_stop"), "one override serves both"


def _write_live_state(home, *, pid, updated_at, work, agents):
    (home.home / "gateway.lock").write_text(json.dumps({"pid": os.getpid(), "kind": "hermes-gateway"}), encoding="utf-8")
    (home.home / "gateway_state.json").write_text(json.dumps({
        "pid": pid, "kind": "hermes-gateway", "gateway_state": "running", "updated_at": updated_at,
        "active_agents": agents, "active_work": work}), encoding="utf-8")


def test_live_sessions_names_the_gateway_work_from_its_fresh_state_record(home, io):
    from datetime import datetime, UTC

    fresh = datetime.now(UTC).isoformat()
    work = [
        {"kind": "chat", "session": "agent:architect:local:dm:x", "elapsed_s": 4186.4, "model": "m"},
        {"kind": "cron", "job_id": "1d40753a57e0", "elapsed_s": 1188},
        {"kind": "delegation", "delegation_id": "d1"},
    ]
    _write_live_state(home, pid=os.getpid(), updated_at=fresh, work=work, agents=4)
    assert io.live_sessions() == [
        "chat turn agent:architect:local:dm:x, running 4186s",
        "cron job 1d40753a57e0, running 1188s",
        "background delegation d1",
        "1 active agent run(s) the gateway does not name",
    ]
    _write_live_state(home, pid=os.getpid(), updated_at=fresh, work=None, agents=1)
    assert io.live_sessions() == ["1 active agent run(s) the gateway does not name"], "the live install's shape tonight"
    _write_live_state(home, pid=os.getpid(), updated_at=fresh, work=[], agents=0)
    assert io.live_sessions() == []


def test_live_sessions_ignores_a_stale_or_foreign_record(home, io):
    from datetime import datetime, timedelta, UTC

    unit = [{"kind": "chat", "session": "s"}]
    stale = (datetime.now(UTC) - timedelta(seconds=121)).isoformat()
    _write_live_state(home, pid=os.getpid(), updated_at=stale, work=unit, agents=1)
    assert io.live_sessions() == [], "older than the gateway's own 120 s freshness rule"
    _write_live_state(home, pid=os.getpid() + 7919, updated_at=datetime.now(UTC).isoformat(), work=unit, agents=1)
    assert io.live_sessions() == [], "a record written by another pid than the gateway.lock one"
    (home.home / "gateway_state.json").write_text("{torn", encoding="utf-8")
    assert io.live_sessions() == []


def test_the_default_gateway_start_is_a_jump_owned_script_that_never_names_a_slot_or_localappdata(home):
    launched = []
    io = RealJumpIO(home, run=Runner(), popen=lambda argv, **kw: launched.append((argv, kw)), sleep=lambda s: None,
                    config={}, base_python="C:/base/python.exe")
    make_home_launcher(home)
    result = io.start_gateway()
    assert result.ok, result.line
    script = home.helper_root / "gateway-start.vbs"
    assert launched[0][0] == ["explorer.exe", str(script)], "explorer starts it inside the signed-in user's session"
    text = script.read_text(encoding="utf-8")
    low = text.lower()
    assert "localappdata" not in low and "venv" not in low and "hermes-agent" not in low
    assert "ScriptFullName" in text, "the home comes from where the script sits"
    assert "bin" in text and "hermes.exe" in text and "gateway restart --yes --detach" in text
    assert "hermes.cmd" not in text and ".cmd" not in low.replace("cmd /c", ""), "never the cmd, not even as a fallback"
    assert str(home.home) not in text, "no home path baked in: the script is the same for any home"


def test_the_gateway_start_script_resolves_to_this_homes_launcher_from_its_own_location(home):
    """Three folders up from the script is the home, which is where the launcher in bin lives."""
    script = home.helper_root / "gateway-start.vbs"
    assert script.parent.parent.parent == home.home


def test_the_default_gateway_start_refuses_loudly_when_the_home_launcher_is_missing(home, io):
    result = io.start_gateway()
    assert not result.ok and "bin" in result.line and "hermes" in result.line and "missing" in result.line


def test_the_home_launcher_is_the_exe_and_a_stale_cmd_is_never_used(home, io):
    """D2: a fresh home publishes bin/hermes.exe; an old hermes.cmd can name a tool folder that is gone."""
    bin_dir = home.home / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "hermes.cmd").write_text("rem python-3.14.7 that no longer exists", encoding="utf-8")
    exe_name = "hermes.exe" if os.name == "nt" else "hermes"
    assert io.home_launcher() == bin_dir / exe_name, "no exe: still the exe path, which the refusal names"
    (bin_dir / exe_name).write_text("stub", encoding="utf-8")
    assert io.home_launcher() == bin_dir / exe_name
    assert io.commands("gateway_stop")[0][0][0] == str(bin_dir / exe_name)


@pytest.mark.parametrize("step", ["pause", "resume", "gateway_stop", "gateway_start"])
def test_a_missing_home_launcher_refuses_by_name_and_never_falls_back_to_the_cmd(home, step):
    bin_dir = home.home / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "hermes.cmd").write_text("rem stale", encoding="utf-8")
    launched = []
    runner = Runner()
    io = RealJumpIO(home, run=runner, popen=lambda argv, **kw: launched.append(argv), sleep=lambda s: None, config={},
                    base_python="C:/base/python.exe")
    if step == "gateway_start":
        result = io.start_gateway()
    elif step == "gateway_stop":
        result = io._run_commands("gateway_stop")
    else:
        result = getattr(io, step)()
    assert not result.ok, result.line
    exe_name = "hermes.exe" if os.name == "nt" else "hermes"
    assert exe_name in result.line and "missing" in result.line and "hermes.cmd" not in result.line
    assert not runner.calls and not launched, "nothing was started"

def make_slot_with_pm(home, slot, python_path):
    """A slot whose own ``pm.environments.project_python`` answers ``python_path``."""
    pm = home.slot_path(slot) / "pm"
    pm.mkdir(parents=True, exist_ok=True)
    (pm / "__init__.py").write_text("", encoding="utf-8")
    source = ["from pathlib import Path", "", "", "def project_python(root):", f"    return Path({str(python_path)!r})", ""]
    (pm / "environments.py").write_text("\n".join(source), encoding="utf-8")


def test_slot_python_is_what_the_slots_own_pm_answers_even_from_a_helper_that_cannot_import_pm(home, tmp_path):
    """D1: the helper copy has no ``pm``. The slot's own checkout does, so ask it, with the same call prepare
    makes from the main process, on a bare interpreter."""
    answer = tmp_path / "env" / "Scripts" / "python.exe"
    make_slot_with_pm(home, "B", answer)
    real = RealJumpIO(home, sleep=lambda s: None, config={}, base_python=sys.executable)
    assert real.slot_python("B") == answer
    assert real.commands("check_gateway_import", "B")[0][0][0] == str(answer)
    assert real.commands("stage_plugins", "B")[0][0][0] == str(answer)


def test_slot_python_asks_the_slot_not_the_running_checkout_and_needs_no_in_tree_venv(home, io):
    io.run.calls.clear()
    io.slot_python("B")
    argv, kwargs = io.run.calls[0]
    assert argv[:3] == ["C:/base/python.exe", "-I", "-c"] and argv[-1] == str(home.slot_path("B"))
    assert "pm.environments" in argv[3] and "project_python" in argv[3]
    assert kwargs["env"]["HERMES_HOME"] == str(home.home), "the install key is read under this home"


def test_an_existing_in_tree_venv_does_not_hide_what_pm_says(home, tmp_path):
    """The live folder still has a 3.11 venv; PM's answer for the slot is the environment the gateway uses."""
    answer = tmp_path / "env" / "python.exe"
    make_slot_with_pm(home, "B", answer)
    legacy = home.slot_path("B") / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    legacy.parent.mkdir(parents=True)
    legacy.write_text("", encoding="utf-8")
    assert RealJumpIO(home, sleep=lambda s: None, config={}, base_python=sys.executable).slot_python("B") == answer


def test_slot_python_that_cannot_be_resolved_fails_loudly_with_the_real_error(home):
    """No pm in the slot: the error names that, instead of drifting to some other Python."""
    real = RealJumpIO(home, sleep=lambda s: None, config={}, base_python=sys.executable)
    with pytest.raises(jump.JumpRefused, match=r"cannot resolve the interpreter of slot B.*pm"):
        real.slot_python("B")
    result = real.run_check("B", "gateway_import")
    assert not result.ok and "cannot resolve the interpreter of slot B" in result.line

def test_the_default_run_decodes_a_childs_utf8_output_instead_of_losing_it():
    from hermes_cli.jump_io import _default_run

    proc = _default_run([sys.executable, "-c", "import sys; sys.stdout.buffer.write('ok \u00e9'.encode('utf-8') + bytes([10]))"])
    assert proc.returncode == 0 and "ok \u00e9" in proc.stdout


def test_a_failing_command_names_the_step_and_the_tail_of_its_error(home, io):
    io.run.codes["check_unused"] = 0
    io.run.codes["--version"] = 3
    result = io.run_check("B", "version")
    assert not result.ok and "check_version" in result.line and "exit 3" in result.line and "it broke" in result.line


def test_pause_and_resume_report_in_the_words_the_protocol_uses(home, io):
    make_home_launcher(home)
    assert io.pause() == flu.StepResult(True, "hermes paused")
    io.run.codes["hermes.exe pause"] = 1
    assert io.pause().line.startswith("hermes pause failed")
    assert io.resume().ok


def test_every_launch_gets_the_homes_hermes_home_so_a_child_never_reads_the_wrong_install(home, io):
    io.run_check("B", "version")
    assert io.run.calls[-1][1]["env"]["HERMES_HOME"] == str(home.home)


def test_the_desktop_step_is_hermes_own_update_build_run_by_the_slots_interpreter(home, io):
    # 12/3 02:05 live: the jump's own pnpm/npm recipe skipped the Electron runtime preparation
    # (pnpm 12 never runs Electron's install script), so prepare-packaging-tools refused the pack.
    io.install_desktop("B")
    resolve, build = io.run.calls
    assert resolve[0][3] == RESOLVE_BOOT, "the slot's interpreter comes from the slot's own pm"
    assert build[0] == ["out line", "-c", DESKTOP_BOOT, str(home.slot_path("B"))]
    assert build[1]["cwd"] == str(home.slot_path("B")) and build[1]["env"]["HERMES_HOME"] == str(home.home)


def test_the_desktop_boot_calls_the_update_build_api_as_it_really_is():
    # The boot is plain text run inside the slot: pin it to the functions and parameters it calls,
    # so an upstream rename fails here and not in a live prepare.
    import inspect

    from hermes_cli import source_build

    compile(DESKTOP_BOOT, "<DESKTOP_BOOT>", "exec")
    assert "{" not in DESKTOP_BOOT and "}" not in DESKTOP_BOOT, "every argv passes through str.format"
    assert list(inspect.signature(source_build._build_desktop_product).parameters) == ["project_root", "env", "publish_stage"]
    deps = inspect.signature(source_build.prepare_source_dependencies).parameters
    assert list(deps)[:2] == ["project_root", "workspaces"] and "env" in deps and "explicit" in deps
    assert {"explicit", "verify"} <= set(inspect.signature(source_build.source_build_env).parameters)
    assert callable(source_build.source_frontends)
    assert "build_update_products" not in DESKTOP_BOOT, "that one also migrates every profile home"


NODE_FAILURE = (
    "  → Preparing Node dependencies\n"
    "file:///C:/h/slots/B/scripts/build/electron-runtime.mjs:46\n"
    "  if (!install) throw new Error('Electron binary is missing or stale and lazy installs are disabled')\n"
    "                ^\n\n"
    "Error: Electron binary is missing or stale and lazy installs are disabled; run an explicit desktop build/update\n"
    "    at prepareElectronRuntime (file:///C:/h/slots/B/scripts/build/electron-runtime.mjs:46:19)\n"
    "    at file:///C:/h/slots/B/apps/desktop/scripts/prepare-packaging-tools.mjs:166:15\n\n"
    "Node.js v26.12.1\n"
)
PYTHON_WRAPPER = (
    "Traceback (most recent call last):\n"
    '  File "<string>", line 1, in <module>\n'
    "subprocess.CalledProcessError: Command '['node', 'x.mjs']' returned non-zero exit status 1.\n"
)


def test_a_failed_step_names_the_error_line_not_a_stack_frame_and_keeps_the_whole_output(home, io):
    def failing(argv, **kwargs):
        io.run.calls.append((list(argv), kwargs))
        if RESOLVE_BOOT in argv:
            return subprocess.CompletedProcess(argv, 0, "C:/slot/python.exe\n", "")
        return subprocess.CompletedProcess(argv, 1, NODE_FAILURE, PYTHON_WRAPPER)

    io.run = failing
    io.run.calls = []
    result = io.install_desktop("B")
    log = home.slots_root / "logs" / "desktop-B.log"
    assert not result.ok
    assert result.line.startswith("desktop: python.exe exit 1: Error: Electron binary is missing or stale")
    assert result.line.endswith(f"(full output: {log})")
    kept = log.read_text(encoding="utf-8")
    assert NODE_FAILURE in kept and PYTHON_WRAPPER in kept and "exit: 1" in kept


def test_a_failure_with_no_error_words_still_names_its_last_content_line(home, io):
    io.run.codes["--version"] = 3
    result = io.run_check("B", "version")
    assert "exit 3: it broke (full output:" in result.line


def test_install_key_matches_pms(home):
    from pm.environments import install_key as pm_key

    for path in (home.slot_path("A"), home.slot_path("B"), home.junction, home.home / "hermes-agent"):
        assert install_key(path) == pm_key(path)
    jump.make_junction(home.junction, home.slot_path("A"))
    assert install_key(home.junction) == pm_key(home.junction) == install_key(home.slot_path("A"))


# --- environment seeding -------------------------------------------------------------------


def test_seed_makes_the_new_key_a_junction_to_the_old_state_and_unseed_removes_only_the_link(home, io):
    installs = home.home / "installs"
    (installs / "oldkey").mkdir(parents=True)
    (installs / "oldkey" / "facts.json").write_text("{}", encoding="utf-8")
    result = io.seed_env(("oldkey", "newkey"))
    assert result.ok and (installs / "newkey" / "facts.json").is_file()
    assert io.seed_env(("oldkey", "newkey")).line.endswith("already seeded")
    io.unseed_env(("oldkey", "newkey"))
    assert not (installs / "newkey").exists() and (installs / "oldkey" / "facts.json").is_file()


def test_seed_refuses_to_overwrite_state_and_tolerates_a_missing_old_one(home, io):
    installs = home.home / "installs"
    assert io.seed_env(("oldkey", "newkey")).ok, "nothing to seed is fine: the first launch builds it"
    (installs / "oldkey").mkdir(parents=True)
    (installs / "newkey").mkdir()
    assert not io.seed_env(("oldkey", "newkey")).ok
    io.unseed_env(("oldkey", "newkey"))
    assert (installs / "newkey").is_dir(), "unseed never removes a real folder"


# --- git: slot creation, fetch, checkout, worktrees ----------------------------------------


@pytest.fixture
def repo_world(tmp_path):
    """A bare origin, and a 'live' checkout of it adopted as slot A behind a junction."""
    layout = jump.Layout(tmp_path / "home")
    layout.slots_root.mkdir(parents=True)
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    git(tmp_path, "init", "--bare", "-b", "force/carry", str(origin))
    git(tmp_path, "clone", str(origin), str(seed))
    (seed / "f.txt").write_text("one", encoding="utf-8")
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "one")
    git(seed, "push", "origin", "HEAD:force/carry")
    git(tmp_path, "clone", "-b", "force/carry", str(origin), str(layout.slot_path("A")))
    jump.make_junction(layout.junction, layout.slot_path("A"))
    io = RealJumpIO(layout, sleep=lambda s: None, config={})
    yield layout, io, origin, seed
    drop_links_then_rmtree(tmp_path)


def test_ensure_fetch_resolve_and_checkout_build_the_inactive_slot_from_real_git(repo_world):
    layout, io, _origin, seed = repo_world
    head_a = git(layout.slot_path("A"), "rev-parse", "HEAD")
    (seed / "f.txt").write_text("two", encoding="utf-8")
    git(seed, "commit", "-am", "two")
    git(seed, "push", "origin", "HEAD:force/carry")
    tip = git(seed, "rev-parse", "HEAD")

    io.ensure_slot("B")
    assert (layout.slot_path("B") / ".git").exists()
    assert git(layout.slot_path("B"), "remote", "get-url", "origin") == git(layout.slot_path("A"), "remote", "get-url", "origin")
    io.fetch("B", "origin", "force/carry")
    assert io.resolve_sha("B", None, "origin", "force/carry") == tip
    assert io.resolve_sha("B", head_a, "origin", "force/carry") == head_a
    io.checkout("B", tip)
    assert io.slot_head("B") == tip and (layout.slot_path("B") / "f.txt").read_text(encoding="utf-8") == "two"
    assert io.slot_head("A") == head_a, "the active slot never moved"
    with pytest.raises(jump.JumpRefused, match="cannot resolve"):
        io.resolve_sha("B", "0" * 40, "origin", "force/carry")


def test_a_new_slot_fetches_a_tracking_remote_that_is_not_origin_and_stays_a_partial_clone(tmp_path):
    """The live install is a blob:none partial clone of the public fork (``origin``) that tracks a second
    remote (``hyperdrive``). The new slot must fetch and build from the tracking remote, and keep the
    partial-clone settings so a blob it lacks is still fetched lazily instead of failing the checkout."""
    layout = jump.Layout(tmp_path / "home")
    layout.slots_root.mkdir(parents=True)
    public, private, seed = tmp_path / "public.git", tmp_path / "private.git", tmp_path / "seed"
    git(tmp_path, "init", "--bare", "-b", "force/carry", str(public))
    git(public, "config", "uploadpack.allowFilter", "true")
    git(tmp_path, "clone", str(public), str(seed))
    (seed / "f.txt").write_text("zero", encoding="utf-8")
    git(seed, "add", "-A")
    git(seed, "commit", "-m", "zero")
    old = git(seed, "rev-parse", "HEAD")
    (seed / "f.txt").write_text("one", encoding="utf-8")
    git(seed, "commit", "-am", "one")
    git(seed, "push", "origin", "HEAD:force/carry")
    git(tmp_path, "clone", "--bare", str(public), str(private))
    (seed / "f.txt").write_text("private", encoding="utf-8")
    git(seed, "commit", "-am", "private only")
    git(seed, "push", str(private), "HEAD:force/carry")
    tip = git(seed, "rev-parse", "HEAD")
    live = layout.slot_path("A")
    git(tmp_path, "clone", "--filter=blob:none", "-b", "force/carry", public.as_uri(), str(live))
    git(live, "remote", "add", "hyperdrive", str(private))
    git(live, "fetch", "--quiet", "hyperdrive")
    git(live, "branch", "--set-upstream-to=hyperdrive/force/carry")
    jump.make_junction(layout.junction, live)
    io = RealJumpIO(layout, sleep=lambda s: None, config={})
    try:
        assert io.tracking(live) == ("hyperdrive", "force/carry")
        io.ensure_slot("B")
        b = layout.slot_path("B")
        assert git(b, "remote", "get-url", "hyperdrive") == git(live, "remote", "get-url", "hyperdrive")
        assert git(b, "remote", "get-url", "origin") == git(live, "remote", "get-url", "origin")
        assert git(b, "config", "--get", "remote.origin.promisor") == "true"
        assert git(b, "config", "--get", "remote.origin.partialclonefilter") == "blob:none"
        old_blob = git(b, "rev-parse", f"{old}:f.txt")
        missing = subprocess.run(["git", "-C", str(live), "cat-file", "--batch-check=%(objectname)", "--batch-all-objects"],
                                 capture_output=True, text=True, check=True).stdout.split()
        assert old_blob not in missing, "the old blob must be absent locally, so the read below can only be lazy"
        assert git(b, "show", f"{old}:f.txt") == "zero", "a blob the slot lacks is fetched lazily from the promisor"
        io.fetch("B", "hyperdrive", "force/carry")
        assert io.resolve_sha("B", None, "hyperdrive", "force/carry") == tip
        io.checkout("B", tip)
        assert (b / "f.txt").read_text(encoding="utf-8") == "private"
        assert io.slot_head("A") == git(live, "rev-parse", "HEAD") != tip, "the active slot never moved"
    finally:
        drop_links_then_rmtree(tmp_path)


def test_tracking_reads_the_upstream_remote_and_branch_of_a_real_checkout(repo_world):
    layout, io, _origin, _seed = repo_world
    assert io.tracking(layout.slot_path("A")) == ("origin", "force/carry")
    git(layout.slot_path("A"), "branch", "--unset-upstream")
    assert io.tracking(layout.slot_path("A")) is None


def test_ensure_slot_refuses_a_folder_that_is_not_a_checkout(repo_world):
    layout, io, *_ = repo_world
    layout.slot_path("B").mkdir()
    (layout.slot_path("B") / "stray.txt").write_text("x", encoding="utf-8")
    with pytest.raises(jump.JumpRefused, match="not a checkout"):
        io.ensure_slot("B")


def test_worktrees_are_repaired_to_the_slots_real_path(repo_world, tmp_path):
    layout, io, *_ = repo_world
    live = layout.slot_path("A")
    work = tmp_path / "worktrees"
    for name in ("w1", "w2"):
        git(live, "worktree", "add", "-b", name, str(work / name))
    gone = work / "w3"
    git(live, "worktree", "add", "-b", "w3", str(gone))
    import shutil

    shutil.rmtree(gone)
    result = io.repair_worktrees(live)
    assert result.ok, result.line
    assert "2 worktree(s)" in result.line and "1 missing on disk" in result.line and "(0 rewritten)" in result.line
    for name in ("w1", "w2"):
        pointer = (work / name / ".git").read_text(encoding="utf-8")
        assert Path(pointer.removeprefix("gitdir:").strip()).resolve() == (live / ".git" / "worktrees" / name).resolve()
        assert git(work / name, "rev-parse", "--show-toplevel")


def test_worktrees_survive_the_move_and_a_later_switch_to_the_other_slot(repo_world, tmp_path):
    """The whole point of the repair: after hermes-agent moves to slot B, the worktrees still work."""
    layout, io, _origin, _seed = repo_world
    live = layout.slot_path("A")
    wt = tmp_path / "wt"
    git(live, "worktree", "add", "-b", "feature", str(wt))
    assert io.repair_worktrees(live).ok
    io.ensure_slot("B")
    io.fetch("B", "origin", "force/carry")
    io.checkout("B", io.resolve_sha("B", None, "origin", "force/carry"))
    io.repoint(layout.slot_path("B"))
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD") == "feature"
    assert git(wt, "status", "--short") == ""
    io.repoint(live)
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD") == "feature"


# --- processes and the lock ----------------------------------------------------------------


def test_processes_inside_finds_a_process_working_in_the_folder_and_ignores_itself(home, io):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(home.slot_path("A")))
    try:
        deadline = time.monotonic() + 15
        found = []
        while not found and time.monotonic() < deadline:
            found = io.processes_inside(home.slot_path("A"))
            time.sleep(0.2)
        assert any(f"pid {child.pid} " in line for line in found), found
        assert io.processes_inside(home.slot_path("B")) == []
        assert io.wait_until_nothing_inside(home.slot_path("A"), 0) is False
    finally:
        child.kill()
        child.wait()
    assert io.wait_until_nothing_inside(home.slot_path("A"), 15) is True


def test_desktop_running_looks_only_at_this_homes_win_unpacked(home, io):
    assert io.desktop_running() is False


def test_relaunch_desktop_needs_the_new_slots_exe(home, io):
    jump.make_junction(home.junction, home.slot_path("A"))
    result = io.relaunch_desktop("A")
    assert not result.ok and "does not exist" in result.line


def test_relaunch_desktop_launches_once_desktop_has_exited(home, io):
    jump.make_junction(home.junction, home.slot_path("A"))
    exe = home.slot_path("A") / "apps" / "desktop" / "release" / "win-unpacked" / "Hermes.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x", encoding="utf-8")
    launched = []
    io.popen = lambda argv, **kw: launched.append(argv)
    result = io.relaunch_desktop("A")
    assert result.ok and launched == [[str(home.junction / "apps" / "desktop" / "release" / "win-unpacked" / "Hermes.exe")]]


def test_a_desktop_that_cannot_be_launched_is_a_failed_step_not_a_crash(home, io):
    jump.make_junction(home.junction, home.slot_path("A"))
    exe = home.slot_path("A") / "apps" / "desktop" / "release" / "win-unpacked" / "Hermes.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x", encoding="utf-8")

    def refuse(argv, **kw):
        raise OSError("not a valid Windows program")

    io.popen = refuse
    result = io.relaunch_desktop("A")
    assert not result.ok and "desktop relaunch failed" in result.line and "switch itself is done" in result.line


def test_the_lock_is_the_update_lock_on_the_slots_folder(home, io, monkeypatch):
    from hermes_cli import update_lock

    monkeypatch.setenv("HERMES_HOME", str(home.home))
    with io.lock():
        marker = update_lock.read_live_update(path=update_lock.update_marker_path(), install_root=home.slots_root)
        assert marker is not None
    assert update_lock.read_live_update(path=update_lock.update_marker_path(), install_root=home.slots_root) is None


def test_without_psutil_the_process_list_comes_from_windows(home):
    """The switch helper runs on a bare interpreter, so adopt must work without psutil."""
    io = RealJumpIO(home, config={})
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(home.slot_path("A"))])
    try:
        deadline = time.monotonic() + 30
        found = []
        while not found and time.monotonic() < deadline:
            found = [p for p in io._cim_processes() if p["pid"] == child.pid]
            time.sleep(0.5)
        assert found and str(home.slot_path("A")) in found[0]["cmdline"][0]
    finally:
        child.kill()
        child.wait()


# --- waiting for exactly one process -------------------------------------------------------


def test_wait_for_pid_exit_returns_when_that_process_ends_and_times_out_while_it_lives(home, io):
    import subprocess
    import sys

    quick = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])  # test stand-in: ok
    try:
        assert io.wait_for_pid_exit(quick.pid, 30) is True
    finally:
        quick.kill()
        quick.wait()
    slow = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # test stand-in: ok
    try:
        assert io.wait_for_pid_exit(slow.pid, 0.3) is False, "a live process times out instead of waiting forever"
    finally:
        slow.kill()
        slow.wait()
    assert io.wait_for_pid_exit(slow.pid, 5) is True, "a process that is already gone counts as closed"


@pytest.mark.skipif(os.name != "nt", reason="OpenProcess is Windows only")
def test_only_an_invalid_pid_error_means_gone_an_access_denied_error_is_a_refusal(home, io, monkeypatch):
    import _winapi

    def denied(*args):
        raise PermissionError(13, "Access is denied", None, 5)

    monkeypatch.setattr(_winapi, "OpenProcess", denied)
    with pytest.raises(jump.JumpRefused, match="cannot watch process 4242"):
        io.wait_for_pid_exit(4242, 1)

    def invalid(*args):
        raise OSError(22, "The parameter is incorrect", None, 87)

    monkeypatch.setattr(_winapi, "OpenProcess", invalid)
    assert io.wait_for_pid_exit(4242, 1) is True


def test_upstream_subject_and_behind_count_come_from_the_tracking_ref_and_fetch_moves_it(repo_world):
    layout, io, _origin, seed = repo_world
    first = io.upstream("origin", "force/carry")
    assert first is not None and first["behind_count"] == 0 and first["subject"] == "one"
    assert first["sha"] == git(layout.junction, "rev-parse", "HEAD")
    (seed / "f.txt").write_text("two", encoding="utf-8")
    git(seed, "commit", "-am", "second change")
    git(seed, "push", "origin", "HEAD:force/carry")
    assert io.upstream("origin", "force/carry")["behind_count"] == 0, "no network until a fetch is asked for"
    assert io.fetch_upstream("origin", "force/carry", 60) is None
    after = io.upstream("origin", "force/carry")
    assert after["behind_count"] == 1 and after["subject"] == "second change"
    assert after["sha"] == git(seed, "rev-parse", "HEAD")
    assert io.upstream("origin", "no/such-branch") is None


def test_a_fetch_that_fails_is_reported_not_raised(repo_world):
    _layout, io, _origin, _seed = repo_world
    problem = io.fetch_upstream("nowhere", "force/carry", 60)
    assert problem and "git fetch nowhere force/carry failed" in problem


def test_commit_subject_reads_the_slots_own_history(repo_world):
    layout, io, _origin, _seed = repo_world
    assert io.commit_subject("A", git(layout.slot_path("A"), "rev-parse", "HEAD")) == "one"
    assert io.commit_subject("A", "0" * 40) is None


# --- prepare --auto: priority, window, disk --------------------------------------------------

PRIORITY_PROBE = "\n".join([
    "import ctypes, subprocess, sys",
    "from pathlib import Path",
    "from hermes_cli import jump",
    "from hermes_cli.jump_io import RealJumpIO",
    "k = ctypes.windll.kernel32",
    "k.GetCurrentProcess.restype = ctypes.c_void_p",
    "k.GetPriorityClass.argtypes = [ctypes.c_void_p]",
    "io = RealJumpIO(jump.Layout(Path(sys.argv[1])))",
    "assert io.lower_priority().ok",
    "print(hex(k.GetPriorityClass(k.GetCurrentProcess())))",
    "child = subprocess.run([sys.executable, '-c', 'import ctypes; k = ctypes.windll.kernel32; "
    "k.GetCurrentProcess.restype = ctypes.c_void_p; k.GetPriorityClass.argtypes = [ctypes.c_void_p]; "
    "print(hex(k.GetPriorityClass(k.GetCurrentProcess())))'], capture_output=True, text=True)",
    "print(child.stdout.strip())",
])


@pytest.mark.skipif(os.name != "nt", reason="priority classes are Windows only")
def test_lower_priority_sets_below_normal_and_children_inherit_it(tmp_path):
    repo = Path(__file__).resolve().parents[2]
    done = subprocess.run([sys.executable, "-c", PRIORITY_PROBE, str(tmp_path)], capture_output=True, text=True,
                          cwd=str(repo), env={**os.environ, "PYTHONPATH": str(repo)}, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.split() == ["0x4000", "0x4000"], done.stdout


def test_every_child_runs_without_a_window(monkeypatch):
    from hermes_cli import jump_io, update_custody

    seen = {}

    def capture(argv, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(update_custody, "run", capture)
    jump_io._default_run(["git", "--version"])
    if os.name == "nt":
        assert seen["creationflags"] & flu.CREATE_NO_WINDOW


def test_free_space_is_read_from_the_slots_volume_and_the_floor_is_configurable(home):
    io = RealJumpIO(home, run=Runner(), popen=lambda *a, **k: None, sleep=lambda s: None, config={})
    assert io.free_space_gb() > 0
    assert io.auto_min_free_gb() == 15
    configured = RealJumpIO(home, run=Runner(), sleep=lambda s: None, config={"budgets": {"auto_min_free_gb": 40}})
    assert configured.auto_min_free_gb() == 40.0


# --- child output is read as UTF-8 and never raises -------------------------------------------

UTF8_CHILD = "import sys; sys.stdout.buffer.write('café ok'.encode('utf-8') + bytes([0x90]) + b' end')"


def test_the_default_runner_reads_utf8_and_replaces_what_it_cannot_decode():
    """D3: the console code page (cp1252) cannot decode byte 0x90 and raised in the reader thread."""
    from hermes_cli import jump_io

    done = jump_io._default_run([sys.executable, "-c", UTF8_CHILD])
    assert done.returncode == 0
    assert "café ok" in done.stdout and done.stdout.endswith(" end"), done.stdout


def test_the_relay_reads_helper_output_as_utf8_with_replacement(tmp_path, capsys):
    code = "import sys; sys.stdout.buffer.write('café'.encode('utf-8') + bytes([0x90, 10]))"
    assert jump._relay([sys.executable, "-c", code], dict(os.environ), 0, str(tmp_path)) == 0
    assert "café" in capsys.readouterr().out
