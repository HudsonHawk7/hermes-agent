"""Only this turn's pictures and videos reach the model (vision.media_past_turns).

A call sends one camera frame per turn; replaying earlier frames would make the model read 10, 20,
50 images per reply. Each outbound request therefore carries the current turn's media and text
stand-ins for every earlier turn's. Regression for the GM ruling of 2026-12-01.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.image_routing import build_native_content_parts
from agent.turn_context import build_api_messages
from gateway.session_ingress_media import capture_native_media
from session_rules.turns import _durable_content
from tests.fixtures.storage_read import conversation
from tests.fixtures.storage_seed import seed_messages, seed_session
from tests.gateway.fixtures.storage_handles import storage_handle

_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108020000009077"
    "53de0000000c4944415408d763f8cfc0f00f00050201ff2ecf3ca10000000049454e44ae426082")
_MEDIA = ("image_url", "input_image", "image", "video_url", "input_video", "video")


class _Agent:
    api_mode = "chat_completions"
    provider, model = "custom", "fake-vision"
    ephemeral_system_prompt = None
    _compression_warning = None
    _current_turn_timestamp = 10_000.0

    @staticmethod
    def _copy_reasoning_content_for_api(_source, _target):
        return None

    @staticmethod
    def _should_sanitize_tool_calls():
        return False


def _config(**vision):
    from hermes_constants import get_hermes_home  # sandboxed per test by conftest
    cfg = {"agent": {"image_input_mode": vision.pop("mode", "native")}, "vision": vision}
    (get_hermes_home() / "config.yaml").write_text(json.dumps(cfg), encoding="utf-8")  # JSON is valid YAML


def _media_parts(message):
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [p for p in content if isinstance(p, dict) and p.get("type") in _MEDIA]


def _text_of(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") == "text")


def _turn(tmp_path, name, text, data=_PNG):
    staged = tmp_path / name
    staged.write_bytes(data)
    path = capture_native_media([staged])[0]["path"]
    parts, skipped = build_native_content_parts(text, [path])
    assert not skipped
    return {"role": "user", "content": parts}, Path(path)


def _seed_turns(db, turns):
    for i, turn in enumerate(turns):
        seed_messages(db, "s", {"role": "user", "content": _durable_content(turn["content"]),
                                "timestamp": 1000.0 + 2 * i})
        seed_messages(db, "s", {"role": "assistant", "content": f"reply {i}", "timestamp": 1001.0 + 2 * i})


def _request(history, agent=None):
    request, _ = build_api_messages(
        agent or _Agent(), history, current_turn_user_idx=len(history) - 1,
        ext_prefetch_cache="", plugin_user_context="", moa_config=None, active_system_prompt="")
    return request


def test_earlier_turns_media_never_reaches_the_model(tmp_path):
    """Three earlier turns each sent a picture; this turn sends one. The model gets one image."""
    _config()
    live = [_turn(tmp_path, f"p{i}.png", f"look at {i}")[0] for i in range(3)]
    db = storage_handle(tmp_path)
    seed_session(db, "s", "bot_room")
    _seed_turns(db, live)
    now, _ = _turn(tmp_path, "now.png", "and now?")
    history = conversation(db, "s") + [now]

    request = _request(history)
    users = [m for m in request if m["role"] == "user"]

    assert len(_media_parts(users[-1])) == 1                     # this turn's frame
    for earlier in users[:-1]:
        assert not _media_parts(earlier), earlier                 # no earlier picture is re-sent
        assert "[picture the user sent at" in _text_of(earlier)   # a text stand-in instead
    assert sum(len(_media_parts(m)) for m in request) == 1


def test_the_visible_history_keeps_its_media(tmp_path):
    """Only the wire copy is stripped: the rows the caller passed in are untouched."""
    _config()
    live, _ = _turn(tmp_path, "p.png", "look at this")
    db = storage_handle(tmp_path)
    seed_session(db, "s", "bot_room")
    _seed_turns(db, [live])
    history = conversation(db, "s") + [{"role": "user", "content": "and the expiry date?"}]

    _request(history)

    assert history[0]["content"] == _durable_content(live["content"])   # unchanged by the send
    assert "[screenshot]" in history[0]["content"]


def test_a_named_window_keeps_that_many_earlier_turns(tmp_path):
    _config(media_past_turns=1)
    live = [_turn(tmp_path, f"p{i}.png", f"look at {i}")[0] for i in range(3)]
    db = storage_handle(tmp_path)
    seed_session(db, "s", "bot_room")
    _seed_turns(db, live)
    history = conversation(db, "s") + [{"role": "user", "content": "and the expiry date?"}]

    users = [m for m in _request(history) if m["role"] == "user"]

    assert not _media_parts(users[0]) and not _media_parts(users[1])
    assert len(_media_parts(users[2])) == 1


@pytest.mark.parametrize("raw", [None, "3", -1, True])
def test_a_bad_or_unset_value_means_this_turn_only(tmp_path, raw):
    from agent.turn_media_policy import resolve_media_past_turns
    assert resolve_media_past_turns({"vision": {"media_past_turns": raw}} if raw is not None else {}) == 0


def test_her_own_earlier_picture_is_not_re_read():
    """An assistant row that carried an image (a render she sent) is stripped like a user one."""
    from agent.turn_media_policy import strip_past_turn_media

    api = [{"role": "assistant", "content": [{"type": "text", "text": "here you go"},
                                             {"type": "image_url",
                                              "image_url": {"url": "data:image/png;base64,AA"}}]},
           {"role": "user", "content": [{"type": "image_url",
                                         "image_url": {"url": "data:image/png;base64,BB"}}]}]

    assert strip_past_turn_media(api, [1000.0, 10_000.0], 1, 0) == 1
    assert not _media_parts(api[0])
    assert "[picture you sent at" in _text_of(api[0])
    assert len(_media_parts(api[1])) == 1


def test_videos_and_tool_rows_follow_the_same_rule():
    """A video part and an earlier tool screenshot go as stand-ins too."""
    from agent.turn_media_policy import strip_past_turn_media

    api = [{"role": "user", "content": [{"type": "text", "text": "watch"},
                                        {"type": "video_url", "video_url": {"url": "https://x/y.mp4"}}]},
           {"role": "tool", "content": [{"type": "text", "text": "page"},
                                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,CC"}}]},
           {"role": "user", "content": "and now?"}]

    assert strip_past_turn_media(api, [n for n in (1000.0, 1001.0, 10_000.0)], 2, 0) == 2
    assert "[video the user sent" in _text_of(api[0])
    assert "[picture a tool returned" in _text_of(api[1])
    assert "page" in _text_of(api[1])


def test_a_tool_envelope_without_a_summary_keeps_its_text():
    from agent.turn_media_policy import strip_past_turn_media

    envelope = {"_multimodal": True, "content": [{"type": "text", "text": "row 12 of 30"},
                                                 {"type": "image_url", "image_url": {"url": "data:image/png;base64,DD"}}]}
    api = [{"role": "tool", "content": envelope}]

    assert strip_past_turn_media(api, [1000.0], 1, 0) == 1
    assert "row 12 of 30" in api[0]["content"]


def test_legacy_anthropic_blocks_lose_their_media():
    """Old rows stash image blocks that the converter re-emits after the build; they go too."""
    from agent.turn_media_policy import strip_past_turn_media

    api = [{"role": "tool", "content": "done",
            "_anthropic_content_blocks": [{"type": "text", "text": "done"},
                                          {"type": "image", "source": {"data": "AA"}}]}]

    assert strip_past_turn_media(api, [1000.0], 1, 0) == 1
    assert [b["type"] for b in api[0]["_anthropic_content_blocks"]] == ["text"]


def test_a_request_hook_that_puts_history_back_is_stripped_again(tmp_path):
    """select_context() may hand back clones of canonical history after the build; they lose media."""
    from agent.turn_media_policy import enforce_after_replacement_hook

    _config()
    earlier, _ = _turn(tmp_path, "old.png", "look at this")
    now, _ = _turn(tmp_path, "now.png", "and now?")
    agent = _Agent()
    request = _request([earlier, now], agent=agent)
    assert sum(len(_media_parts(m)) for m in request) == 1

    # What a context engine may return: the earlier row as it looked before the strip.
    request[0]["content"] = earlier["content"]
    assert enforce_after_replacement_hook(agent, request) == 1
    assert not _media_parts(request[0])
    assert len(_media_parts(request[1])) == 1


def test_no_current_turn_anchor_still_drops_earlier_media():
    """A rebuilt request with no anchor: the last user row is still this turn's."""
    earlier = {"role": "user", "timestamp": 1000.0,
               "content": [{"type": "text", "text": "look"},
                           {"type": "image_url", "image_url": {"url": "data:image/png;base64,EE"}}]}
    now = {"role": "user", "content": [{"type": "text", "text": "and now?"},
                                       {"type": "image_url", "image_url": {"url": "data:image/png;base64,FF"}}]}

    request, _ = build_api_messages(
        _Agent(), [earlier, now], current_turn_user_idx=None,
        ext_prefetch_cache="", plugin_user_context="", moa_config=None, active_system_prompt="")

    users = [m for m in request if m["role"] == "user"]
    assert not _media_parts(users[0])
    assert len(_media_parts(users[1])) == 1


def test_stash_only_media_from_a_hook_is_stripped_even_when_the_text_matches(tmp_path):
    """The signature covers the legacy stash: an old stashed picture cannot pass as a current row."""
    from agent.turn_media_policy import enforce_after_replacement_hook

    _config()
    earlier, _ = _turn(tmp_path, "old.png", "look at this")
    now, _ = _turn(tmp_path, "now.png", "and now?")
    agent = _Agent()
    request = _request([earlier, now], agent=agent)
    current = request[-1]
    assert current["role"] == "user" and len(_media_parts(current)) == 1

    # A hook puts back a row with this turn's exact text but an older stashed picture: with a
    # signature over ``content`` alone it would have matched and kept that picture.
    request.insert(1, {"role": "user", "content": current["content"],
                       "_anthropic_content_blocks": [{"type": "image", "source": {"data": "AA"}}]})

    assert enforce_after_replacement_hook(agent, request) >= 1
    assert not request[1]["_anthropic_content_blocks"]
    assert not _media_parts(request[1])
    assert len(_media_parts(current)) == 1


def test_the_allowlist_does_not_survive_into_the_next_turn(tmp_path):
    """Turn 2 treats turn 1's picture as history, even on the same agent object."""
    _config()
    first, _ = _turn(tmp_path, "one.png", "look")
    second, _ = _turn(tmp_path, "two.png", "and now?")
    agent = _Agent()

    turn_one = _request([first], agent=agent)
    assert len(_media_parts(turn_one[-1])) == 1

    turn_two = _request([first, second], agent=agent)
    old_user = turn_two[0]
    assert old_user["role"] == "user" and "look" in _text_of(old_user)
    assert not _media_parts(old_user)
    assert sum(len(_media_parts(m)) for m in turn_two) == 1


def test_the_funnel_with_moa_keeps_this_turns_frame(tmp_path, monkeypatch):
    """Through assemble_api_request: MoA appends to this turn's row and the frame still survives.

    Red at a build-time-only snapshot: the MoA append changes the row's signature, so the
    enforcement pass would turn the camera frame into a stand-in.
    """
    import copy
    import logging

    import hermes_cli.config
    from agent.turn_request_assembly import assemble_api_request
    from run_agent import AIAgent

    _config()
    earlier, _ = _turn(tmp_path, "old.png", "look at this")
    now, _ = _turn(tmp_path, "now.png", "and now?")
    cfg = {"agent": {"image_input_mode": "native"}, "vision": {"media_past_turns": None}}
    monkeypatch.setattr(hermes_cli.config, "load_config_readonly", lambda: cfg)
    monkeypatch.setattr(hermes_cli.config, "load_config", lambda: cfg)
    monkeypatch.setattr("agent.moa_loop.aggregate_moa_context",
                        lambda **kw: "moa: three reference views")

    agent = AIAgent(
        platform="cli", provider="openrouter", api_key="fixture-key",
        base_url="https://openrouter.ai/api/v1", model="anthropic/claude-sonnet-4.6",
        quiet_mode=True, skip_context_files=True, skip_memory=True,
        save_trajectories=False, enabled_toolsets=["file"],
    )
    history = [{"role": "system", "content": "Stable prompt"}, earlier,
               {"role": "assistant", "content": "I see the kettle."}, now]
    before = copy.deepcopy(history)
    try:
        agent._current_turn_timestamp = 10_000.0
        result = assemble_api_request(
            agent, messages=history, current_turn_user_idx=3, _ext_prefetch_cache="",
            _plugin_user_context="", moa_config={"reference_models": [], "aggregator": {}},
            active_system_prompt="Stable prompt", original_user_message="and now?",
            pending_moa_prepared_request=None, request_logger=logging.getLogger(__name__),
        )
        users = [m for m in result.api_messages if m.get("role") == "user"]
        assert len(users) == 2, [m.get("role") for m in result.api_messages]
        assert len(_media_parts(users[-1])) == 1, "this turn's camera frame must reach the model"
        assert "moa: three reference views" in _text_of(users[-1])
        assert not _media_parts(users[0]), "the earlier turn's picture must not"
        assert "picture" in _text_of(users[0]) or "Image" in _text_of(users[0])
        assert history == before
    finally:
        agent.close()


def test_an_allowlist_is_not_reused_by_the_next_request(tmp_path):
    """The allowlist is consumed, so a request that skipped the build step is judged afresh."""
    from agent.turn_media_policy import enforce_after_replacement_hook

    _config()
    earlier, _ = _turn(tmp_path, "old.png", "look at this")
    now, _ = _turn(tmp_path, "now.png", "and now?")
    agent = _Agent()
    assert enforce_after_replacement_hook(agent, _request([earlier, now], agent=agent)) == 0
    assert getattr(agent, "_turn_media_allowed", "unset") is None

    # A hook hands over a request it built itself: the old picture is history again.
    stray = [{"role": "user", "content": [{"type": "image_url",
                                           "image_url": {"url": "data:image/png;base64,ZZ"}}]},
             {"role": "user", "content": [{"type": "text", "text": "and now?"}]}]
    assert enforce_after_replacement_hook(agent, stray) == 1
    assert not _media_parts(stray[0])


def test_a_row_rewritten_before_the_selection_hook_keeps_its_media(tmp_path):
    """MoA appends to this turn's row after the build; the funnel re-snapshots, so the frame stays.

    Ordering under test (agent/turn_request_assembly.py): build -> MoA/prefill -> remember -> select
    -> enforce. A snapshot taken at build time would no longer match the rewritten row.
    """
    from agent.turn_media_policy import enforce_after_replacement_hook, remember_allowed_media

    _config()
    earlier, _ = _turn(tmp_path, "old.png", "look at this")
    now, _ = _turn(tmp_path, "now.png", "and now?")
    agent = _Agent()
    request = _request([earlier, now], agent=agent)

    # MoA context lands as a trailing text part on this turn's multimodal row.
    request[-1]["content"] = [*request[-1]["content"], {"type": "text", "text": "\n\nmoa refs"}]
    remember_allowed_media(agent, request)

    assert enforce_after_replacement_hook(agent, request) == 0
    assert len(_media_parts(request[-1])) == 1
    assert not _media_parts(request[0])


def test_a_hook_that_returns_the_current_turn_keeps_its_media(tmp_path):
    """The fail-closed direction: a clone of this turn's own row still carries its picture."""
    from agent.turn_media_policy import enforce_after_replacement_hook

    _config()
    earlier, _ = _turn(tmp_path, "old.png", "look")
    now, _ = _turn(tmp_path, "now.png", "and now?")
    agent = _Agent()
    request = _request([earlier, now], agent=agent)
    current = json.loads(json.dumps(request[-1]))

    request[-1] = current
    assert enforce_after_replacement_hook(agent, request) == 0
    assert len(_media_parts(request[-1])) == 1

