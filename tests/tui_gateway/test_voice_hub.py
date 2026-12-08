"""VH1 — the Voice Hub is the one owner of the microphone (design t_e850e163).

These tests drive the real gateway dispatch path and the real ``speech.wake_word.listener`` detector. Only
the audio backend (``_import_audio``), the device-diagnostic probe and the wake engine are faked;
the fake backend records every ``InputStream`` it is asked to open, so "the microphone opened
once" is a count, not an inference.

The machine lease file is redirected to a temp dir (``HERMES_GATEWAY_LOCK_DIR``) so a test never
contends with the gateway the GM is actually using.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import types

import pytest
from pydantic import ValidationError

from speech.wake_word import listener as wake_word
from tui_gateway import server, voice_hub
from tui_gateway.contracts import prompt_voice
from tui_gateway.transport import bind_transport, reset_transport

FIELDS = {"status", "owner_surface", "since", "stop_reason"}


# ── fakes: the audio backend is the only thing that isn't real ─────────────────────────────────


class _FakeEngine:
    """Stands in for the wake-word model: never fires, so nothing beyond the arm happens."""

    frame_length = 1280

    def process(self, frame) -> bool:
        return False

    def reset(self) -> None:
        pass

    def close(self) -> None:
        pass


class _Frames:
    """A silent device block, numpy-free.

    These tests run in the core test environment, where the ``[voice]`` extra (and therefore numpy)
    is not installed — a bare ``import numpy`` at module scope errored the whole file there. The
    capture loop asks a block only for ``ndim``, ``len``, ``abs`` and ``max``, and the fake engine
    never reads a sample, so this is all a fake device has to be.
    """

    ndim = 1

    def __init__(self, frames: int) -> None:
        self._frames = frames

    def __len__(self) -> int:
        return self._frames

    def __abs__(self) -> _Frames:
        return self

    def max(self) -> int:
        return 0


class _FakeStream:
    """One PortAudio input stream. Building it IS opening the device — that is what we count."""

    def __init__(self, opens: list, **kwargs) -> None:
        opens.append(kwargs)
        self.samplerate = kwargs.get("samplerate", wake_word.SAMPLE_RATE)
        self.closed = False

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def abort(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True

    def read(self, frames: int, **kwargs):
        threading.Event().wait(0.005)  # health: allow HX013 -- fake device frame cadence
        return _Frames(frames), False


@pytest.fixture
def mic(monkeypatch, tmp_path):
    """A real detector over a fake microphone. Yields the list of device opens (one dict each)."""
    opens: list = []
    monkeypatch.setenv("HERMES_GATEWAY_LOCK_DIR", str(tmp_path / "machine-locks"))
    monkeypatch.setattr(
        wake_word, "_import_audio",
        lambda: (types.SimpleNamespace(InputStream=lambda **kw: _FakeStream(opens, **kw)), None))
    monkeypatch.setattr(wake_word, "_describe_input_device", lambda *a, **k: {"name": "fake-mic"})
    monkeypatch.setattr(wake_word, "_build_engine", lambda cfg: _FakeEngine())
    monkeypatch.setattr(wake_word, "load_wake_word_config",
                        lambda: {"enabled": True, "capture": "local", "phrase": "hey hermes"})
    monkeypatch.setattr(wake_word, "wake_surface_enabled", lambda surface, cfg: True)
    monkeypatch.setattr(wake_word, "check_wake_word_requirements",
                        lambda cfg=None, **kw: {"available": True, "phrase": "hey hermes",
                                                "provider": "fake", "local_input_available": True,
                                                "hint": ""})
    yield opens
    voice_hub.hub().reset()
    if wake_word._current_detector() is not None:  # a real teardown, lease included
        wake_word.stop_listening(owner=wake_word._detector_owner)


def _rpc(req: dict, transport=None) -> dict:
    """One RPC to completion with the transport the gateway binds around a real request."""
    token = bind_transport(transport if transport is not None else types.SimpleNamespace(_closed=False))
    try:
        return server.handle_request(req)
    finally:
        reset_transport(token)


def _wake_start(surface: str) -> dict:
    return {"id": f"wake-{surface}", "method": "wake.start", "params": {"surface": surface}}


def _state() -> dict:
    return _rpc({"id": "vh-state", "method": "voice_hub.state", "params": {}})["result"]


def _transport() -> types.SimpleNamespace:
    return types.SimpleNamespace(_closed=False)


# ── AC4: exactly four fields, pinned by the contract ───────────────────────────────────────────


def test_voice_hub_state_is_exactly_four_fields(mic):
    payload = _state()
    assert set(payload) == FIELDS
    assert payload == {"status": "idle", "owner_surface": None, "since": payload["since"],
                       "stop_reason": None}

    # The contract is closed: a client can rely on the shape, and a fifth field fails loudly.
    prompt_voice.VoiceHubStateResult.model_validate(payload)
    with pytest.raises(ValidationError):
        prompt_voice.VoiceHubStateResult.model_validate({**payload, "listening": True})

    # The state machine is exactly the three published statuses.
    assert [s.value for s in prompt_voice.VoiceHubStatus] == ["armed", "idle", "stopped"]

    assert _rpc(_wake_start("tui"), transport=_transport())["result"]["started"] is True
    armed = _state()
    assert set(armed) == FIELDS
    assert (armed["status"], armed["owner_surface"], armed["stop_reason"]) == ("armed", "tui", None)
    assert armed["since"] >= payload["since"]

    assert _rpc({"id": "wake-stop", "method": "wake.stop", "params": {}},
                transport=types.SimpleNamespace(_closed=False))["result"]["stopped"] is False
    stopped = _state()
    assert set(stopped) == FIELDS
    assert (stopped["status"], stopped["owner_surface"], stopped["stop_reason"]) == (
        "armed", "tui", None)  # a non-owner's stop changes nothing


# ── AC2: two claimants, one owner, one device open ─────────────────────────────────────────────


def test_two_surfaces_get_one_owner_and_open_the_device_once(mic):
    tui, gui = _transport(), _transport()

    # Concurrently, as two surfaces in the one gateway really arrive.
    results: dict = {}
    barrier = threading.Barrier(2)

    def arm(surface: str, transport) -> None:
        barrier.wait(timeout=10)
        results[surface] = _rpc(_wake_start(surface), transport=transport)["result"]

    threads = [threading.Thread(target=arm, args=("tui", tui)),
               threading.Thread(target=arm, args=("gui", gui))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    started = [s for s, r in results.items() if r["started"]]
    refused = [r for r in results.values() if not r["started"]]
    assert len(started) == 1, results
    assert len(refused) == 1 and refused[0]["reason"] == "owned", results
    assert refused[0]["owner_surface"] == started[0]

    # The refusal is the detector's own typed error, not a string convention.
    winner = started[0]
    assert _state()["status"] == "armed" and _state()["owner_surface"] == winner
    with pytest.raises(wake_word.WakeWordInUse):
        voice_hub.hub().claim("gui" if winner == "tui" else "tui", _transport())

    # …and the input device was opened exactly once for the pair.
    assert len(mic) == 1
    assert wake_word.owns_listener(voice_hub.hub().snapshot()[0]) is True


# ── AC1 + AC3: a config value never arms anything, and idle never opens the mic ────────────────


def test_idle_hub_opens_nothing_for_ten_minutes_with_wake_word_enabled(mic):
    """``wake_word.enabled: true`` + ten idle minutes of real gateway traffic = 0 capture sessions.

    Ten minutes is 600 one-second ticks, and every tick goes through the real dispatcher
    (``server.handle_request``) with the same two reads a client makes: the light (``voice_hub.state``)
    and the status probe that re-arms a client from config (``wake.status``). The measure is the
    fake PortAudio backend: zero ``InputStream`` constructions, so zero capture sessions, so zero
    transcription requests — nothing here can arm the listener except a person's ``wake.start``.
    """
    assert wake_word.load_wake_word_config()["enabled"] is True   # the config that used to auto-arm
    for second in range(600):
        assert _state()["status"] == "idle", second
        status = _rpc({"id": f"wake-status-{second}", "method": "wake.status",
                       "params": {"surface": "tui"}})["result"]
        assert status["listening"] is False and status["owned_by_caller"] is False, second
        assert wake_word._current_detector() is None, second
    assert mic == []                       # zero capture sessions, counted at the device
    assert _state()["status"] == "idle"    # the gateway's own Hub, same answer after ten minutes


def test_arming_is_not_restored_from_config_after_a_restart(mic):
    assert _rpc(_wake_start("tui"), transport=_transport())["result"]["started"] is True
    assert _state()["status"] == "armed"
    assert wake_word.load_wake_word_config()["enabled"] is True

    # A restart: the process forgets every claim, and the detector dies with the old process.
    wake_word.stop_listening(owner=voice_hub.hub().snapshot()[0])
    voice_hub.hub().reset()

    fresh = _state()
    assert fresh["status"] == "idle"
    assert fresh["owner_surface"] is None
    assert wake_word.load_wake_word_config()["enabled"] is True  # config still says on…
    assert wake_word._current_detector() is None                 # …and nothing is listening
    assert len(mic) == 1                                         # no device re-opened by itself


# ── AC4: the light follows the mic, so a voice turn closes it and the turn end re-opens it ─────


def test_a_voice_turn_closes_the_hub_and_the_turn_end_reopens_it(mic, monkeypatch):
    """``voice.record`` hands the mic to STT: armed → idle → armed, with the claim kept.

    A surface that claims the mic and publishes ``armed`` while STT is capturing draws a light that
    lies, so the handoff moves the Hub too (``pause`` at the record start, ``resume`` when the turn
    ends). The claim survives the pause — ``owner_surface`` stays ``tui`` — so the resume can only
    land on the surface that owns the mic.
    """
    from hermes_cli import voice

    monkeypatch.setattr(voice, "start_continuous", lambda **kw: True)
    monkeypatch.setattr(voice, "stop_continuous", lambda **kw: None)
    monkeypatch.setattr(server, "_session_voice_enabled", lambda session_id: True)

    transport = _transport()
    assert _rpc(_wake_start("tui"), transport=transport)["result"]["started"] is True
    assert _state()["status"] == "armed"

    recorded = _rpc({"id": "rec-start", "method": "voice.record",
                     "params": {"action": "start", "session_id": "sid-1"}}, transport=transport)
    assert recorded["result"]["status"] == "recording", recorded

    during = _state()
    assert (during["status"], during["owner_surface"], during["stop_reason"]) == (
        "idle", "tui", "paused")

    stopped = _rpc({"id": "rec-stop", "method": "voice.record", "params": {"action": "stop"}},
                   transport=transport)
    assert stopped["result"]["status"] == "stopped", stopped

    after = _state()
    assert (after["status"], after["owner_surface"], after["stop_reason"]) == ("armed", "tui", None)
    assert wake_word.owns_listener(voice_hub.hub().snapshot()[0]) is True


# ── AC5: the lease is an OS-level named lock, so another HERMES_HOME is still refused ──────────


def test_mic_lease_path_does_not_follow_hermes_home(monkeypatch, tmp_path):
    monkeypatch.delenv("HERMES_GATEWAY_LOCK_DIR", raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home-a"))
    first = wake_word._lock_path()
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home-b"))
    assert wake_word._lock_path() == first


def test_second_gateway_on_a_scratch_hermes_home_is_refused_with_one_device_open(mic, tmp_path):
    assert _rpc(_wake_start("tui"), transport=_transport())["result"]["started"] is True
    assert len(mic) == 1

    scratch_home = tmp_path / "scratch-home"
    scratch_home.mkdir()
    (scratch_home / "config.yaml").write_text("wake_word:\n  enabled: true\n", encoding="utf-8")
    child = textwrap.dedent(
        """
        import json, types
        import speech.wake_word.listener as ww

        opens = []

        class _Frames:
            ndim = 1
            def __init__(self, n): self._n = n
            def __len__(self): return self._n
            def __abs__(self): return self
            def max(self): return 0

        class _Engine:
            frame_length = 1280
            def process(self, frame): return False
            def reset(self): pass
            def close(self): pass

        class _Stream:
            samplerate = 16000
            def __init__(self, **kw): opens.append(kw)
            def start(self): pass
            def stop(self): pass
            def abort(self): pass
            def close(self): pass
            def read(self, frames, **kw): return _Frames(frames), False

        ww._import_audio = lambda: (types.SimpleNamespace(InputStream=_Stream), None)
        ww._describe_input_device = lambda *a, **k: {"name": "fake-mic"}
        ww._build_engine = lambda cfg: _Engine()
        ww.load_wake_word_config = lambda: {"enabled": True, "capture": "local"}
        ww.wake_surface_enabled = lambda surface, cfg: True
        ww.check_wake_word_requirements = lambda cfg=None, **kw: {
            "available": True, "phrase": "hey hermes", "provider": "fake",
            "local_input_available": True, "hint": ""}

        from tui_gateway import server
        from tui_gateway.transport import bind_transport, reset_transport
        token = bind_transport(types.SimpleNamespace(_closed=False))
        try:
            reply = server.handle_request({"id": "1", "method": "wake.start",
                                          "params": {"surface": "tui"}})
        finally:
            reset_transport(token)
        print("RESULT " + json.dumps(reply["result"], sort_keys=True))
        print("OPENS %d" % len(opens))
        """
    )
    env = {**os.environ, "HERMES_HOME": str(scratch_home)}
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    proc = subprocess.run([sys.executable, "-c", child], cwd=repo_root, env=env,
                          capture_output=True, text=True, timeout=300, check=False)

    # The gateway owns stdout for JSON-RPC framing, so a child process's prints land on stderr.
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output[-4000:]
    result = json.loads(output.split("RESULT ", 1)[1].splitlines()[0])
    assert result["started"] is False, output
    assert result["reason"] == "owned", output          # the detector's typed WakeWordInUse
    assert "OPENS 0" in output, output                  # refused before the device was touched
    assert len(mic) == 1                                # the first owner still holds the one open


# ── VH3: the Hub carries the listening guard, and never owns one it did not create ─────────────


class _FakeGuard:
    """Stands in for ``tools.voice_guard.VoiceGuard``: counts closes, reports a doctor read."""

    def __init__(self) -> None:
        self.closed = 0
        self.started = 0

    def state(self) -> dict:
        return {"frames": 30, "speech_frames": 10, "utterances": 1, "cancelled_frames": 0,
                "dropped_short": 0, "late_reference_frames": 0, "max_reference_lag_ms": 0.0,
                "degraded": False, "reference": "loopback",
                "reference_pump": {"running": True, "frames": 30},
                "settings": "echo_cancel=aec3 vad=silero vad_threshold=0.1"}

    def start_reference(self) -> bool:
        self.started += 1
        return True

    def stop_reference(self) -> None:
        pass

    def close(self) -> None:
        self.closed += 1


def test_a_restarted_hub_has_no_guard_to_report(mic):
    """The listener never starts on its own: a fresh gateway reports no guard until a claim."""
    voice_hub.hub().reset()
    assert voice_hub.hub().guard_state() is None


def test_the_doctor_read_never_enters_the_four_field_light(mic):
    """VH1 AC4 still pins the light: the guard's counters live behind ``voice_hub.guard``."""
    guard = _FakeGuard()
    voice_hub.hub().armed("tui", _transport(), guard=guard)
    try:
        assert set(_state()) == {"status", "owner_surface", "since", "stop_reason"}
        report = _rpc({"id": "vh-guard", "method": "voice_hub.guard", "params": {}})["result"]["guard"]
        assert report["frames"] == 30 and report["reference"] == "loopback"
        assert report["reference_pump"]["running"] is True
        assert report["settings"].startswith("echo_cancel=aec3")
    finally:
        voice_hub.hub().reset()


def test_the_hub_closes_a_guard_it_created_and_never_one_it_was_handed(mic):
    """Ownership: arming with a guard makes the Hub its owner; ``attach_guard`` does not.

    A listener's guard outlives a Hub reset — closing it there would cut a live capture stream's
    canceller out from under it, which is exactly the kind of silent breakage this card is about.
    """
    owned = _FakeGuard()
    tui = _transport()
    voice_hub.hub().armed("tui", tui, guard=owned)
    assert voice_hub.hub().release(_transport()) is False, "a stranger cannot release the claim"
    assert owned.closed == 0
    assert voice_hub.hub().release(tui) is True
    assert owned.closed == 1, "the Hub must close a guard it created"
    assert voice_hub.hub().guard_state() is None

    foreign = _FakeGuard()
    voice_hub.hub().attach_guard(foreign)
    assert voice_hub.hub().guard_state()["frames"] == 30
    voice_hub.hub().reset()
    assert foreign.closed == 0, "a listener's guard must survive a Hub reset"
    assert voice_hub.hub().guard_state() is None

    voice_hub.hub().attach_guard(None)  # a listener that has ended clears the read
    assert voice_hub.hub().guard_state() is None


def test_a_poll_heal_repaints_the_light_without_dropping_the_guard(mic):
    """VH8's heal and VH3's guard must coexist: a repaint is not a re-arm.

    Re-arming through ``armed()`` would take ``guard=None`` and forget the guard this Hub owns
    (leaking its backends), so the poll heal calls ``republish_armed`` instead. Proven both ways:
    the doctor read keeps reporting through the repaint, release still closes the guard exactly
    once, and a repaint with no claim behind it invents no owner.
    """
    hub = voice_hub.hub()
    owned = _FakeGuard()
    tui = _transport()
    hub.armed("tui", tui, guard=owned)
    with hub._lock:  # the drift VH8 heals: claim kept, detector running, status bare idle
        hub._status, hub._stop_reason = voice_hub.IDLE, None

    hub.republish_armed("tui")

    state = _state()
    assert state["status"] == "armed" and state["owner_surface"] == "tui"
    assert hub.guard_state()["frames"] == 30, "the guard in force must survive a repaint"

    assert hub.release(tui) is True
    assert owned.closed == 1, "ownership survives the repaint, so release still closes it"

    hub.republish_armed("ghost")  # nothing is claimed: a repaint must not invent an owner
    assert hub.state()["status"] == voice_hub.STOPPED
    assert hub.state()["owner_surface"] is None
# ── VH8: one-click stop closes capture with named stop_reason ─────────────────────────────────


def test_owner_stop_sets_user_stop_and_closes_device(mic):
    """One-click stop on the listening light: device closes; hub stop_reason user_stop.

    Hub publish uses status=stopped on full release (idle is reserved for pause while the
    claim is kept). The light treats both as not-listening; AC2's 'closes capture' is the
    detector going away + stop_reason user_stop.
    """
    transport = _transport()
    assert _rpc(_wake_start("gui"), transport=transport)["result"]["started"] is True
    assert len(mic) == 1
    assert _state()["status"] == "armed"

    stop = _rpc(
        {"id": "vh8-stop", "method": "wake.stop", "params": {"reason": "user_stop"}},
        transport=transport,
    )
    assert stop["result"]["stopped"] is True, stop
    after = _state()
    assert after["status"] == "stopped"
    assert after["owner_surface"] is None
    assert after["stop_reason"] == "user_stop"
    assert wake_word._current_detector() is None
    assert len(mic) == 1  # no second open; stop closed the only stream


def test_stop_with_capture_failed_reason_is_honest(mic):
    """Capture death must publish capture_failed — never leave status armed."""
    transport = _transport()
    assert _rpc(_wake_start("gui"), transport=transport)["result"]["started"] is True

    stop = _rpc(
        {"id": "vh8-cap", "method": "wake.stop", "params": {"reason": "capture_failed"}},
        transport=transport,
    )
    assert stop["result"]["stopped"] is True, stop
    after = _state()
    assert after["status"] in ("idle", "stopped")
    assert after["stop_reason"] == "capture_failed"
    assert after["owner_surface"] is None


def test_unknown_stop_reason_falls_back_to_user_stop(mic):
    transport = _transport()
    assert _rpc(_wake_start("gui"), transport=transport)["result"]["started"] is True
    stop = _rpc(
        {"id": "vh8-bad", "method": "wake.stop", "params": {"reason": "not_a_real_reason"}},
        transport=transport,
    )
    assert stop["result"]["stopped"] is True, stop
    assert _state()["stop_reason"] == "user_stop"


def test_voice_hub_state_heals_idle_while_detector_listening(mic):
    """VH8 F1: bare idle drift while the detector runs must publish armed on poll.

    Client polls voice_hub.state every 500ms; if the hub snapshot drifted to idle
    without an intentional pause/detect handoff, the light would blank while
    wake.status still says LISTENING. Heal re-arms on the same claim.
    """
    transport = _transport()
    assert _rpc(_wake_start("gui"), transport=transport)["result"]["started"] is True
    assert _state()["status"] == "armed"
    assert wake_word.is_listening() is True

    # Simulate drift: claim kept, detector still running, status bare idle.
    hub = voice_hub.hub()
    with hub._lock:
        hub._status = voice_hub.IDLE
        hub._stop_reason = None
    assert hub.state()["status"] == "idle"

    healed = _state()
    assert healed["status"] == "armed", healed
    assert healed["owner_surface"] == "gui"
    assert healed["stop_reason"] is None
    assert wake_word.is_listening() is True


def test_voice_hub_state_does_not_heal_intentional_pause(mic, monkeypatch):
    """Paused for a voice turn stays idle — light must follow the mic handoff."""
    from hermes_cli import voice

    monkeypatch.setattr(voice, "start_continuous", lambda **kw: True)
    monkeypatch.setattr(voice, "stop_continuous", lambda **kw: None)
    monkeypatch.setattr(server, "_session_voice_enabled", lambda session_id: True)

    transport = _transport()
    assert _rpc(_wake_start("tui"), transport=transport)["result"]["started"] is True
    recorded = _rpc(
        {"id": "rec-start", "method": "voice.record",
         "params": {"action": "start", "session_id": "sid-heal"}},
        transport=transport,
    )
    assert recorded["result"]["status"] == "recording", recorded
    during = _state()
    assert during["status"] == "idle"
    assert during["stop_reason"] == "paused"
