"""``hermes jump`` end to end: the real CLI, real git, real junctions and the real update lock, in a sandbox.

Each test builds its own home: a bare origin, a "live" ``hermes-agent`` checkout with agent worktrees registered
in its .git, a desktop-plugins folder and an installs state. Only the heavy machine-wide commands (Python deps, the
Desktop pack, the gateway, ``hermes pause``) are stand-ins from ``jump_stand_in.py``, wired through
``slots/jump-config.json``. While prepare runs, a live process holds every file of the active slot open and sits
in it, as a running Hermes does.

Set ``HERMES_JUMP_SANDBOX_ROOT`` to keep the runs somewhere you can look at (the proof runs use
``S:\\ForceAgents\\architect\\sandbox\\jump``); otherwise they live in pytest's temp folder.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from hermes_cli import jump
from hermes_cli.jump_io import install_key
from tests.hermes_cli.jump_support import assert_contract, drop_links_then_rmtree, git, tree_digest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="junctions and detached processes are Windows-specific here")

REPO = Path(__file__).resolve().parents[2]
STAND_IN = Path(__file__).resolve().with_name("jump_stand_in.py")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class World:
    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.origin = root / "origin.git"
        self.seed = root / "seed"
        self.worktrees = root / "worktrees"
        self.layout = jump.Layout(self.home)
        self.port = free_port()
        self.procs: list[subprocess.Popen] = []
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("HERMES_", "PYTEST"))},
            "HERMES_HOME": str(self.home),
            "PYTHONPATH": str(REPO),
            "PYTHONIOENCODING": "utf-8",
        }

    # --- building ------------------------------------------------------------------------
    def build(self) -> World:
        self.root.mkdir(parents=True, exist_ok=True)
        git(self.root, "init", "--bare", "-b", "force/carry", str(self.origin))
        git(self.root, "clone", str(self.origin), str(self.seed))
        self.commit("one")
        self.home.mkdir()
        git(self.root, "clone", "-b", "force/carry", str(self.origin), str(self.layout.junction))
        for name in ("wt1", "wt2", "wt3"):
            git(self.layout.junction, "worktree", "add", "-b", f"agent-{name}", str(self.worktrees / name))
        old_key = install_key(self.layout.junction)
        (self.home / "installs" / old_key).mkdir(parents=True)
        (self.home / "installs" / old_key / "facts.json").write_text("{}", encoding="utf-8")
        (self.layout.desktop_plugins / "demo-plugin").mkdir(parents=True)
        (self.layout.desktop_plugins / "demo-plugin" / "plugin.js").write_text("// old desktop half\n", encoding="utf-8")
        self.write_config()
        return self

    def commit(self, text: str) -> str:
        (self.seed / "f.txt").write_text(text, encoding="utf-8")
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-m", text)
        git(self.seed, "push", "origin", "HEAD:force/carry")
        return git(self.seed, "rev-parse", "HEAD")

    def write_config(self) -> None:
        py, tool = sys.executable, str(STAND_IN)
        commands = {
            "python_deps": [[py, tool, "build", "{slot}"]],
            "complete_source": [[py, tool, "noop"]],
            "desktop": [[py, tool, "desktop", "{slot}"]],
            "stage_plugins": [[py, tool, "stage-plugins", "{slot}", "{next}"]],
            "check_version": [[py, tool, "check", "{slot}", "version"]],
            "check_plugins": [[py, tool, "check", "{slot}", "plugins"]],
            "check_gateway_import": [[py, tool, "check", "{slot}", "gateway_import"]],
            "pause": [[py, tool, "pause"]],
            "resume": [[py, tool, "resume"]],
            "gateway_stop": [[py, tool, "gateway-stop", "{home}"]],
            "gateway_start": [[py, tool, "gateway-run", "{home}", str(self.port)]],
        }
        self.layout.slots_root.mkdir(parents=True, exist_ok=True)
        self.layout.config_path.write_text(json.dumps({
            "commands": commands,
            "health_url": f"http://127.0.0.1:{self.port}/health",
            "budgets": {"health_seconds": 12, "stop_seconds": 20},
        }), encoding="utf-8")

    # --- running -------------------------------------------------------------------------
    def jump(self, *args: str, timeout: int = 240) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "hermes_cli.main", "jump", *args],
            cwd=str(REPO), env=self.env, capture_output=True, text=True, timeout=timeout, check=False,
        )

    def spawn(self, argv: list[str], **kwargs) -> subprocess.Popen:
        proc = subprocess.Popen(argv, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, **kwargs)
        self.procs.append(proc)
        return proc

    def start_gateway(self) -> dict:
        self.spawn([sys.executable, str(STAND_IN), "gateway-run", str(self.home), str(self.port)], cwd=str(self.home))
        return self.health(wait=15)

    def health(self, wait: float = 0) -> dict:
        deadline = time.monotonic() + wait
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as resp:
                    return json.loads(resp.read())
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.3)

    def hold_open(self, folder: Path) -> subprocess.Popen:
        ready = self.root / "holder.ready"
        ready.unlink(missing_ok=True)
        proc = self.spawn([sys.executable, str(STAND_IN), "hold", str(folder), str(ready)], cwd=str(folder))
        deadline = time.monotonic() + 30
        while not ready.is_file():
            assert time.monotonic() < deadline and proc.poll() is None, "holder did not start"
            time.sleep(0.2)
        assert int(ready.read_text(encoding="utf-8")) > 0
        return proc

    def state(self) -> dict:
        return jump.load_state(self.layout)

    def target(self) -> Path:
        return Path(os.path.realpath(self.layout.junction))

    def close(self) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
        for proc in self.procs:
            proc.wait()
        lock = self.home / "gateway.lock"
        if lock.is_file():
            import psutil

            try:
                psutil.Process(json.loads(lock.read_text(encoding="utf-8"))["pid"]).kill()
            except (psutil.NoSuchProcess, ValueError, OSError):
                pass
        if not os.environ.get("HERMES_JUMP_SANDBOX_ROOT"):
            drop_links_then_rmtree(self.root)


@pytest.fixture
def world(request, tmp_path):
    base = os.environ.get("HERMES_JUMP_SANDBOX_ROOT")
    root = Path(base) / f"{request.node.name[:40]}-{int(time.time())}" if base else tmp_path / "world"
    built = World(root).build()
    yield built
    built.close()


def adopt(world: World) -> None:
    done = world.jump("adopt", "--apply", "--by", "test")
    assert done.returncode == 0, done.stdout + done.stderr


def worktree_pointer(path: Path) -> Path:
    text = (path / ".git").read_text(encoding="utf-8").strip().removeprefix("gitdir:").strip()
    return Path(os.path.realpath(text))


# --- adopt (J3) ----------------------------------------------------------------------------


def test_adopt_plan_changes_nothing(world):
    before = tree_digest(world.layout.junction)
    plan = world.jump("adopt")
    assert plan.returncode == 0, plan.stdout + plan.stderr
    assert "PLAN rename" in plan.stdout and "PLAN junction" in plan.stdout
    assert not jump.is_link(world.layout.junction) and tree_digest(world.layout.junction) == before
    assert not world.layout.slot_path("A").exists() and not world.layout.state_path.exists()


def test_adopt_turns_the_live_folder_into_slot_a_and_the_worktrees_follow_it(world):
    old_head = git(world.layout.junction, "rev-parse", "HEAD")
    adopt(world)
    slot_a = world.layout.slot_path("A")
    assert jump.is_link(world.layout.junction) and world.target() == slot_a.resolve()
    assert git(slot_a, "rev-parse", "HEAD") == old_head
    state = world.state()
    assert state["active"] == "A" and state["slots"]["A"]["sha"] == old_head and state["slots"]["A"]["adopted"]
    assert jump.read_active_file(world.layout) == "A"
    log = [json.loads(x) for x in world.layout.publish_log_path.read_text(encoding="utf-8").splitlines()]
    assert log[-1]["step"] == "adopt" and log[-1]["outcome"] == "adopted"
    seed = world.home / "installs" / install_key(slot_a)
    assert jump.is_link(seed) and (seed / "facts.json").is_file(), "slot A starts on the live folder's environment"
    for name in ("wt1", "wt2", "wt3"):
        wt = world.worktrees / name
        assert worktree_pointer(wt) == (slot_a / ".git" / "worktrees" / name).resolve()
        assert git(wt, "rev-parse", "--abbrev-ref", "HEAD") == f"agent-{name}"


def test_adopt_refuses_safely_while_a_process_runs_inside_the_live_folder(world):
    """The process scan sees working folders only where psutil exists; on a bare interpreter the guard is the
    rename itself, which Windows refuses while anything holds the folder. Either way: exit 2, nothing changed."""
    before = tree_digest(world.layout.junction)
    holder = world.hold_open(world.layout.junction)
    refused = world.jump("adopt", "--apply", "--wait-seconds", "0")
    assert refused.returncode == 2, refused.stdout + refused.stderr
    text = refused.stdout + refused.stderr
    assert "processes still run from inside" in text or "could not rename the live folder, nothing changed" in text, text
    assert holder.poll() is None
    assert not jump.is_link(world.layout.junction) and tree_digest(world.layout.junction) == before
    assert not world.layout.slot_path("A").exists()
    assert not world.layout.state_path.exists() and not world.layout.active_slot_file.exists()


def test_adopt_refuses_while_the_gateway_runs(world):
    world.start_gateway()
    refused = world.jump("adopt", "--apply")
    assert refused.returncode == 2 and "the gateway is running" in refused.stdout
    assert not jump.is_link(world.layout.junction)


def test_adopt_undoes_everything_when_the_slot_fails_verification(world):
    (world.layout.junction / "FAIL_CHECK").write_text("x", encoding="utf-8")
    before = tree_digest(world.layout.junction)
    failed = world.jump("adopt", "--apply")
    assert failed.returncode == 4, failed.stdout + failed.stderr
    assert "FAILED and undone" in failed.stdout
    live = world.layout.junction
    assert not jump.is_link(live) and live.is_dir() and tree_digest(live) == before
    assert not world.layout.slot_path("A").exists() and not world.layout.state_path.exists()
    assert not (world.home / "installs" / install_key(world.layout.slot_path("A"))).exists()
    for name in ("wt1", "wt2", "wt3"):
        assert worktree_pointer(world.worktrees / name) == (live / ".git" / "worktrees" / name).resolve()
        assert git(world.worktrees / name, "rev-parse", "--abbrev-ref", "HEAD") == f"agent-{name}"


# --- the full cycle: prepare under load, switch, back ---------------------------------------


def test_prepare_leaves_the_running_slot_untouched_then_switch_and_back(world):
    adopt(world)
    slot_a, slot_b = world.layout.slot_path("A"), world.layout.slot_path("B")
    gateway = world.start_gateway()
    assert Path(gateway["root"]) == slot_a.resolve()
    holder = world.hold_open(world.layout.junction)  # a live process holding the active slot's files, cwd inside it
    tip = world.commit("two")
    digest_a = tree_digest(slot_a)
    plugins_before = (world.layout.desktop_plugins / "demo-plugin" / "plugin.js").read_text(encoding="utf-8")

    plan = world.jump("prepare")
    assert plan.returncode == 0 and "PLAN" in plan.stdout and not slot_b.exists()

    lock_holder = world.spawn([sys.executable, str(STAND_IN), "hold-lock", str(REPO), str(world.root / "lock.ready")])
    deadline = time.monotonic() + 30
    while not (world.root / "lock.ready").is_file():
        assert time.monotonic() < deadline and lock_holder.poll() is None, "lock holder did not start"
        time.sleep(0.2)
    blocked = world.jump("prepare", "--apply")
    assert blocked.returncode == 2 and "another update holds the lock" in blocked.stdout, blocked.stdout + blocked.stderr
    assert not slot_b.exists() and world.state()["slots"]["B"]["sha"] is None
    lock_holder.kill()
    lock_holder.wait()

    prepared = world.jump("prepare", "--apply")
    assert prepared.returncode == 0, prepared.stdout + prepared.stderr
    assert f"jump prepare ok slot B sha={tip}" in prepared.stdout

    assert tree_digest(slot_a) == digest_a, "prepare changed a byte in the active slot"
    assert holder.poll() is None and world.health()["pid"] == gateway["pid"], "prepare disturbed the running Hermes"
    assert git(slot_b, "rev-parse", "HEAD") == tip and (slot_b / "built.txt").read_text(encoding="utf-8") == tip
    assert (slot_b / "apps" / "desktop" / "release" / "win-unpacked" / "Hermes.exe").is_file()
    record = world.state()["slots"]["B"]
    assert record["ready"] and record["sha"] == tip and all(c["ok"] for c in record["checks"].values())
    assert (world.layout.desktop_plugins_next / "demo-plugin" / "plugin.js").read_text(encoding="utf-8").endswith(f"{tip}\n")
    assert (world.layout.desktop_plugins / "demo-plugin" / "plugin.js").read_text(encoding="utf-8") == plugins_before
    assert world.target() == slot_a.resolve() and world.state()["active"] == "A"

    switch_plan = world.jump("switch")
    assert switch_plan.returncode == 0 and "PLAN" in switch_plan.stdout and world.target() == slot_a.resolve()

    switched = world.jump("switch", "--apply", "--by", "gm-test")
    assert switched.returncode == 0, switched.stdout + switched.stderr
    assert world.target() == slot_b.resolve() and world.state()["active"] == "B"
    assert jump.read_active_file(world.layout) == "B"
    after = world.health()
    assert after["pid"] != gateway["pid"] and Path(after["root"]) == slot_b.resolve(), "the new gateway runs from slot B"
    assert git(world.layout.junction, "rev-parse", "HEAD") == tip
    assert (world.layout.desktop_plugins / "demo-plugin" / "plugin.js").read_text(encoding="utf-8").endswith(f"{tip}\n")
    assert (world.layout.desktop_plugins_prev / "demo-plugin" / "plugin.js").read_text(encoding="utf-8") == plugins_before
    pending = json.loads(world.layout.restart_pending_path.read_text(encoding="utf-8"))
    assert pending["slot"] == "B" and pending["sha"] == tip
    assert tree_digest(slot_a) == digest_a and holder.poll() is None, "switch changed slot A or killed what ran in it"
    assert (world.home / "quiet-window.log").read_text(encoding="utf-8").split() == ["pause", "resume"]
    history = world.state()["history"]
    assert [(h["kind"], h["from_slot"], h["to_slot"], h["by"]) for h in history] == [
        ("adopt", None, "A", "test"), ("switch", "A", "B", "gm-test")]

    status = world.jump("status")
    assert status.returncode == 0 and "active slot : B" in status.stdout and "by gm-test" in status.stdout
    as_json = world.jump("status", "--json")
    assert as_json.returncode == 0, as_json.stdout + as_json.stderr
    contract = json.loads(as_json.stdout)
    assert_contract(contract)
    assert contract["active"] == "B" and contract["busy"] is False and contract["slots"]["B"]["sha"] == tip
    assert [(h["kind"], h["by"], h["outcome"]) for h in contract["history"]] == [
        ("switch", "gm-test", "ok"), ("adopt", "test", "ok")]
    assert "Desktop restart is pending" in status.stdout
    for name in ("wt1", "wt2", "wt3"):
        assert git(world.worktrees / name, "rev-parse", "--abbrev-ref", "HEAD") == f"agent-{name}"

    back = world.jump("back", "--apply", "--by", "gm-test")
    assert back.returncode == 0, back.stdout + back.stderr
    assert world.target() == slot_a.resolve() and world.state()["active"] == "A"
    restored = world.health()
    assert restored["pid"] not in (gateway["pid"], after["pid"]) and Path(restored["root"]) == slot_a.resolve()
    assert (world.layout.desktop_plugins / "demo-plugin" / "plugin.js").read_text(encoding="utf-8") == plugins_before
    assert tree_digest(slot_a) == digest_a and holder.poll() is None
    assert [h["kind"] for h in world.state()["history"]] == ["adopt", "switch", "back"]
    log = [json.loads(x)["outcome"] for x in world.layout.publish_log_path.read_text(encoding="utf-8").splitlines()]
    assert log == ["adopted", "ready", "switched", "switched"]
    for name in ("wt1", "wt2", "wt3"):
        assert git(world.worktrees / name, "rev-parse", "--abbrev-ref", "HEAD") == f"agent-{name}"


def test_a_switch_whose_new_gateway_cannot_start_rolls_back_to_the_old_slot(world):
    adopt(world)
    slot_a, slot_b = world.layout.slot_path("A"), world.layout.slot_path("B")
    gateway = world.start_gateway()
    world.commit("two")
    assert world.jump("prepare", "--apply").returncode == 0
    (slot_b / "BROKEN").write_text("this slot's gateway refuses to start", encoding="utf-8")
    digest_a = tree_digest(slot_a)
    plugins_before = (world.layout.desktop_plugins / "demo-plugin" / "plugin.js").read_text(encoding="utf-8")

    failed = world.jump("switch", "--apply")
    assert failed.returncode == 4, failed.stdout + failed.stderr
    assert "FAILED and rolled back" in failed.stdout
    assert world.target() == slot_a.resolve() and world.state()["active"] == "A"
    assert jump.read_active_file(world.layout) == "A"
    back_up = world.health(wait=15)
    assert Path(back_up["root"]) == slot_a.resolve() and back_up["pid"] != gateway["pid"], "the old gateway is running again"
    assert (world.layout.desktop_plugins / "demo-plugin" / "plugin.js").read_text(encoding="utf-8") == plugins_before
    assert (world.layout.desktop_plugins_next / "demo-plugin" / "plugin.js").is_file(), "the staged plugins were put back"
    assert tree_digest(slot_a) == digest_a and [(h["kind"], h["outcome"]) for h in world.state()["history"]] == [("adopt", "ok"), ("switch", "rolled_back")]
    assert (world.home / "quiet-window.log").read_text(encoding="utf-8").split()[-1] == "resume"
    status = world.jump("status")
    assert "last failed switch" in status.stdout


def test_back_refuses_once_the_old_slot_was_re_prepared(world):
    adopt(world)
    world.start_gateway()
    world.commit("two")
    assert world.jump("prepare", "--apply").returncode == 0
    assert world.jump("switch", "--apply").returncode == 0
    world.commit("three")
    assert world.jump("prepare", "--apply").returncode == 0, "re-prepares slot A while B runs"
    slot_b = world.layout.slot_path("B")
    refused = world.jump("back", "--apply")
    assert refused.returncode == 2 and "no longer holds the version it last ran" in refused.stdout
    assert world.target() == slot_b.resolve() and world.state()["active"] == "B"


def test_a_failing_check_blocks_the_switch(world):
    adopt(world)
    world.start_gateway()
    world.commit("two")
    assert world.jump("prepare", "--apply").returncode == 0
    (world.layout.slot_path("B") / "FAIL_CHECK").write_text("x", encoding="utf-8")
    reprepared = world.jump("prepare", "--apply", "--to", git(world.layout.slot_path("B"), "rev-parse", "HEAD"))
    assert reprepared.returncode == 1 and "checks failed: version, plugins, gateway_import" in reprepared.stdout
    state = world.state()["slots"]["B"]
    assert not state["ready"] and not state["checks"]["version"]["ok"]
    refused = world.jump("switch", "--apply")
    assert refused.returncode == 2 and "not prepared" in refused.stdout


def test_desktop_handshake_streams_accepted_before_the_wait_then_switches_once_that_pid_exits(world):
    """The real CLI: ACCEPTED reaches the reader while the helper is still waiting, and only that pid is waited on."""
    adopt(world)
    gateway = world.start_gateway()
    world.commit("two")
    assert world.jump("prepare", "--apply").returncode == 0
    slot_a = world.layout.slot_path("A").resolve()
    desktop = world.spawn([sys.executable, "-c", "import time; time.sleep(300)"])

    stuck = world.jump("switch", "--apply", "--relaunch-desktop", "--desktop-pid", str(desktop.pid),
                       "--desktop-wait-timeout", "3")
    assert stuck.returncode == 2, stuck.stdout + stuck.stderr
    assert stuck.stdout.splitlines()[0] == "ACCEPTED", "every precheck had passed, so Desktop was told to close"
    assert stuck.stderr.strip().endswith("REFUSED: Desktop did not close within 3 s")
    assert world.target() == slot_a and world.state()["active"] == "A" and world.health()["pid"] == gateway["pid"]
    assert (world.home / "quiet-window.log").read_text(encoding="utf-8").split() == ["pause", "resume"]

    proc = subprocess.Popen(
        [sys.executable, "-m", "hermes_cli.main", "jump", "switch", "--apply", "--relaunch-desktop",
         "--desktop-pid", str(desktop.pid)],
        cwd=str(REPO), env=world.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout.readline().strip() == "ACCEPTED"
        assert proc.poll() is None and world.target() == slot_a, "still waiting for Desktop: nothing has moved"
        desktop.kill()
        out, err = proc.communicate(timeout=180)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, out + err
    assert world.state()["active"] == "B" and world.target() == world.layout.slot_path("B").resolve()


def test_prepare_auto_fetches_builds_the_tip_in_the_spare_and_leaves_everything_running(world):
    """The real CLI, no flags but --auto: fetch, build slot B at the tip, nothing else moves; a second run has nothing to do."""
    adopt(world)
    gateway = world.start_gateway()
    slot_a = world.layout.slot_path("A").resolve()
    digest_a = tree_digest(slot_a)
    tip = world.commit("two")

    built = world.jump("prepare", "--auto")
    assert built.returncode == 0, built.stdout + built.stderr
    assert f"prepared slot B sha={tip}" in built.stdout
    state = world.state()
    assert state["active"] == "A" and state["slots"]["B"]["sha"] == tip and state["slots"]["B"]["ready"]
    assert world.target() == slot_a and world.health()["pid"] == gateway["pid"]
    assert tree_digest(slot_a) == digest_a, "the active slot was not touched"
    last = json.loads(world.layout.publish_log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["by"] == "auto" and last["outcome"] == "prepared"

    again = world.jump("prepare", "--auto")
    assert again.returncode == 0 and "nothing to do" in again.stdout and "slot B already holds" in again.stdout

    mixed = world.jump("prepare", "--auto", "--skip-desktop")
    assert mixed.returncode == 2 and "REFUSED: --auto takes no other arguments" in mixed.stderr
