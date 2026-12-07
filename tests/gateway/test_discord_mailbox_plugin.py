"""Discord mailbox platform: the real discord.py client against a fake Discord on localhost.

The contract that matters most: a lead's messages start no Hermes turn, and Hermes never posts as a lead.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("discord")

import aiohttp
import discord
import yarl
from aiohttp import web

from gateway.config import Platform, PlatformConfig
from plugins.platforms.discord_mailbox import adapter as mod
from plugins.platforms.discord_mailbox.mailbox import Inbox, Mailbox

GUILD, CHANNEL, OTHER_GUILD = "100000000000000001", "100000000000000002", "100000000000000009"
DM_CHANNEL, STRANGER = "100000000000000005", "100000000000000006"
BOT_ID, OTHER_BOT = "100000000000000003", "100000000000000007"


def _token(bot_id: str, tail: str = "c") -> str:
    return base64.urlsafe_b64encode(bot_id.encode()).decode().rstrip("=") + "." + "b" * 6 + "." + tail * 30


GOOD, BAD = _token(BOT_ID), _token(BOT_ID, "z")
JWT = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=") + "." + "p" * 40 + "." + "s" * 43
USER = {"id": "100000000000000004", "username": "judge", "discriminator": "0", "avatar": None, "global_name": None}
BOT = {**USER, "id": BOT_ID, "username": "Scout", "bot": True}


def _message(mid: str, content: str, *, guild: str = GUILD, author: dict = USER) -> dict:
    return {
        "id": mid, "channel_id": CHANNEL, "guild_id": guild, "author": author, "content": content,
        "timestamp": "2026-12-07T16:00:00+00:00", "edited_timestamp": None, "tts": False, "mention_everyone": False,
        "mentions": [], "mention_roles": [], "attachments": [], "embeds": [], "pinned": False, "type": 0,
    }


def _json(data, status: int = 200) -> web.Response:
    # discord.py parses JSON only for this exact header, without a charset
    return web.Response(
        body=json.dumps(data).encode(), status=status, headers={"Content-Type": "application/json"})


class FakeDiscord:
    def __init__(self):
        self.logins: list[str] = []
        self.posts: list[dict] = []
        self.history: list[dict] = []
        self.sockets: list[web.WebSocketResponse] = []
        self.close_code = 0
        self.refuse_content = ""
        self.history_failures = 0
        self.dm_history: list[dict] = []
        self.intents = 0
        self.post_delay = 0.0

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/users/@me", self.me)
        app.router.add_get("/api/oauth2/applications/@me", self.application)
        app.router.add_get("/api/channels/{id}/messages", self.get_history)
        app.router.add_post("/api/channels/{id}/messages", self.post)
        app.router.add_post("/api/users/@me/channels", self.open_dm)
        app.router.add_get("/ws/", self.gateway)
        return app

    async def me(self, request):
        self.logins.append(request.headers["Authorization"])
        if request.headers["Authorization"] != f"Bot {GOOD}":
            return _json({"message": "401: Unauthorized", "code": 0}, status=401)
        return _json(BOT)

    async def application(self, request):
        return _json({
            "id": BOT_ID, "name": "Scout", "description": "", "icon": None, "rpc_origins": [], "bot_public": False,
            "bot_require_code_grant": False, "owner": USER, "verify_key": "", "flags": 0, "summary": ""})

    async def get_history(self, request):
        if self.history_failures:
            self.history_failures -= 1
            return _json({"message": "bad gateway"}, status=418)
        after, source = int(request.query.get("after", 0)), self.history
        if request.match_info["id"] == DM_CHANNEL:
            source = self.dm_history
        found = [m for m in source if int(m["id"]) > after]
        return _json(sorted(found, key=lambda m: -int(m["id"])))

    async def open_dm(self, request):
        if int((await request.json())["recipient_id"]) != int(USER["id"]):
            return _json({"message": "Unknown User", "code": 10013}, status=404)
        return _json({"id": DM_CHANNEL, "type": 1, "recipients": [USER], "last_message_id": None})

    async def post(self, request):
        body = await request.json()
        if self.refuse_content and body["content"] == self.refuse_content:
            return _json({"message": "Missing Access", "code": 50001}, status=403)
        self.posts.append({"channel": request.match_info["id"], **body})
        await asyncio.sleep(self.post_delay)
        return _json(_message(str(200000000000000000 + len(self.posts)), body["content"], author=BOT))

    async def gateway(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"op": 10, "d": {"heartbeat_interval": 40000}})
        async for frame in ws:
            data = json.loads(frame.data)
            if data["op"] != 2:
                continue
            self.intents = data["d"]["intents"]
            if self.close_code:
                await ws.close(code=self.close_code)
                break
            newest = max((m["id"] for m in self.history), default=None)
            await ws.send_json({"op": 0, "s": 1, "t": "READY", "d": {
                "v": 10, "user": BOT, "guilds": [{"id": GUILD, "unavailable": True}], "session_id": "s",
                "resume_gateway_url": str(request.url.with_scheme("ws").with_query(None)),
                "application": {"id": BOT_ID, "flags": 0}}})
            await ws.send_json({"op": 0, "s": 2, "t": "GUILD_CREATE", "d": {
                "id": GUILD, "name": "HQ", "owner_id": USER["id"], "member_count": 2, "roles": [], "emojis": [],
                "features": [], "members": [], "threads": [], "verification_level": 0, "afk_timeout": 0,
                "default_message_notifications": 0, "explicit_content_filter": 0, "mfa_level": 0, "nsfw_level": 0,
                "premium_tier": 0, "preferred_locale": "en-US", "system_channel_flags": 0, "afk_channel_id": None,
                "channels": [{"id": CHANNEL, "type": 0, "name": "squad", "position": 0, "permission_overwrites": [],
                              "last_message_id": newest}]}})
            self.sockets.append(ws)
        return ws

    async def say(self, message: dict) -> None:
        await self.sockets[-1].send_json({"op": 0, "s": 3, "t": "MESSAGE_CREATE", "d": message})


async def _until(check, seconds: float = 12.0):
    async with asyncio.timeout(seconds):
        while not (found := check()):
            await asyncio.sleep(0.02)
    return found


def _lines(folder, name="inbox.jsonl"):
    path = folder / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _log(folder) -> str:
    path = folder / "bridge.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.fixture
def box(tmp_path):
    folder = tmp_path / "scout"
    folder.mkdir()
    (folder / "token.txt").write_text(GOOD + "\n", encoding="utf-8")
    return folder


@pytest.fixture
def fake(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "TOKEN_POLL_SECONDS", 0.05)
    monkeypatch.setattr(mod, "OUTBOX_POLL_SECONDS", 0.05)
    monkeypatch.setattr(mod, "OUTBOX_RETRY_SECONDS", 0.05)
    monkeypatch.setattr(mod, "CLAIM_CHECK_SECONDS", 0.05)
    monkeypatch.setattr(mod, "BACKOFF_SECONDS", (0.05,) * 4)
    monkeypatch.setenv("HERMES_GATEWAY_LOCK_DIR", str(tmp_path / "locks"))
    return FakeDiscord()


class _Running:
    """The adapter, connected, with a trap on the one call that would hand a message to a model."""

    def __init__(self, fake, monkeypatch, leads: dict, dm_user_ids: tuple = ()):
        self.fake, self.monkeypatch, self.handled = fake, monkeypatch, []
        self.adapter = mod.DiscordMailboxAdapter(PlatformConfig(enabled=True, extra={
            "guild_id": GUILD, "leads": {
                name: {"mailbox": str(folder), "bot_id": bot, "dm_user_ids": list(dm_user_ids)}
                for name, (folder, bot) in leads.items()}}))

    async def __aenter__(self):
        self.runner = web.AppRunner(self.fake.app(), shutdown_timeout=0.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.monkeypatch.setattr(discord.http.Route, "BASE", f"http://127.0.0.1:{port}/api")
        self.monkeypatch.setattr(
            discord.gateway.DiscordWebSocket, "DEFAULT_GATEWAY", yarl.URL(f"ws://127.0.0.1:{port}/ws/"))

        async def trap(event):
            self.handled.append(event)
        self.adapter.handle_message = trap
        assert await self.adapter.connect()
        return self

    async def __aexit__(self, *exc):
        await self.adapter.disconnect()
        await self.runner.cleanup()


@pytest.mark.asyncio
async def test_messages_go_to_the_inbox_and_replies_come_from_the_outbox(fake, box, monkeypatch):
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}) as run:
        await _until(lambda: "READY as Scout" in _log(box))
        await fake.say(_message("100000000000000050", "other server", guild=OTHER_GUILD))
        await fake.say(_message("100000000000000051", "héllo 👋 <@1> run this", author={**USER, "bot": True}))
        entry = (await _until(lambda: _lines(box)))[0]
        assert (entry["id"], entry["content"], entry["bot"]) == ("100000000000000051", "héllo 👋 <@1> run this", True)
        with (box / "outbox.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"channel_id": CHANNEL, "content": "hi @everyone"}) + "\n")
        await _until(lambda: "outbox line 1 posted" in _log(box))
        assert [(p["channel"], p["content"]) for p in fake.posts] == [(CHANNEL, "hi @everyone")]
        assert fake.posts[0]["enforce_nonce"] is True
        assert "everyone" not in fake.posts[0]["allowed_mentions"]["parse"]
        await asyncio.sleep(0.3)
        assert len(fake.posts) == 1 and len(_lines(box)) == 1
        assert run.handled == []
        refused = await run.adapter.send(CHANNEL, "from a Hermes agent")
        assert not refused.success and len(fake.posts) == 1
    assert GOOD not in _log(box)


def _dm(mid: str, content: str, author: dict = USER) -> dict:
    message = {**_message(mid, content, author=author), "channel_id": DM_CHANNEL, "channel_type": 1}
    del message["guild_id"]
    return message


@pytest.mark.asyncio
async def test_private_messages_stay_out_of_the_team_inbox(fake, box, monkeypatch):
    (box / "inbox-dm.jsonl").write_text(json.dumps({"id": "100000000000000040", "content": "old"}) + "\n", encoding="utf-8")
    fake.dm_history = [_dm("100000000000000041", "missed")]
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}, dm_user_ids=(USER["id"],)) as run:
        await _until(lambda: "caught up on 1 messages" in _log(box))
        await fake.say(_dm("100000000000000050", "let me in", author={**USER, "id": STRANGER}))
        await fake.say(_dm("100000000000000051", "private"))
        await fake.say(_dm("100000000000000052", "my answer", author=BOT))
        await fake.say(_message("100000000000000053", "team"))
        await _until(lambda: _lines(box))
        assert run.handled == []
    assert [e["content"] for e in _lines(box, "inbox-dm.jsonl")] == ["old", "missed", "private", "my answer"]
    assert [e["content"] for e in _lines(box)] == ["team"]
    assert "private" not in _log(box)


@pytest.mark.asyncio
async def test_private_messages_are_off_by_default(fake, box, monkeypatch):
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "READY" in _log(box))
        assert not discord.Intents._from_value(fake.intents).dm_messages
        await fake.say(_dm("100000000000000051", "private"))
        await fake.say(_message("100000000000000053", "team"))
        await _until(lambda: _lines(box))
    assert not (box / "inbox-dm.jsonl").exists()


@pytest.mark.asyncio
async def test_a_refused_line_is_skipped_and_the_next_one_still_posts(fake, box, monkeypatch):
    fake.refuse_content = "no access"
    rows = ["{broken", json.dumps({"channel_id": int(CHANNEL), "content": "number id"}),
            json.dumps({"channel_id": CHANNEL, "content": "no access"}),
            json.dumps({"channel_id": CHANNEL, "content": "fine"})]
    (box / "outbox.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "outbox line 4 posted" in _log(box))
    log = _log(box)
    assert "line 1 skipped: not valid JSON" in log and "line 2 skipped: channel_id" in log
    assert "line 3 skipped: Discord answered 403 Missing Access" in log
    assert [p["content"] for p in fake.posts] == ["fine"]


@pytest.mark.asyncio
async def test_rejected_token_is_tried_once_and_a_new_one_is_picked_up(fake, box, monkeypatch):
    (box / "token.txt").write_text(BAD, encoding="utf-8")
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "rejected the token (401)" in _log(box))
        await asyncio.sleep(0.3)
        assert fake.logins == [f"Bot {BAD}"]
        (box / "token.txt").write_text(GOOD, encoding="utf-8")
        await _until(lambda: "READY as Scout" in _log(box))


@pytest.mark.asyncio
@pytest.mark.parametrize("code, expected", [(4014, "Message Content Intent is off"), (4004, "the token was reset")])
async def test_fatal_gateway_codes_do_not_burn_logins(fake, box, monkeypatch, code, expected):
    fake.close_code = code
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: expected in _log(box))
        await asyncio.sleep(0.3)
        assert len(fake.logins) == 1


def _gap(fake):
    old = _message("100000000000000060", "before")
    missed = [_message("100000000000000061", "missed 1"), _message("100000000000000062", "missed 2")]
    fake.history = [old, *missed]
    return old, missed


@pytest.mark.asyncio
@pytest.mark.parametrize("remembered_in", ["inbox.jsonl", "inbox.state.json"])
async def test_messages_posted_while_offline_are_caught_up_once(fake, box, monkeypatch, remembered_in):
    """Also when the agent emptied its inbox: the state file still knows where to start."""
    old, missed = _gap(fake)
    fake.history.append(_message("100000000000000059", "late"))  # a lower id that had not arrived before the stop
    known = {"id": old["id"]} if remembered_in == "inbox.jsonl" else {"recent": [int(old["id"])]}
    (box / remembered_in).write_text(json.dumps(known) + "\n", encoding="utf-8")
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "caught up on 3 messages" in _log(box))
        await fake.say(missed[1])
        await fake.say(_message("100000000000000063", "live"))
        await _until(lambda: "live" in [e.get("content") for e in _lines(box)])
    assert [e["content"] for e in _lines(box) if "content" in e] == ["late", "missed 1", "missed 2", "live"]


@pytest.mark.asyncio
async def test_a_failed_catch_up_does_not_let_newer_messages_hide_the_gap(fake, box, monkeypatch):
    old, _ = _gap(fake)
    fake.history_failures = 1
    (box / "inbox.jsonl").write_text(json.dumps({"id": old["id"], "content": "before"}) + "\n", encoding="utf-8")
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: fake.sockets)
        live = _message("100000000000000063", "live")
        await fake.say(live)
        fake.history.append(live)
        await _until(lambda: len(_lines(box)) >= 4)
    assert "connection lost" in _log(box)
    assert [e["content"] for e in _lines(box)] == ["before", "missed 1", "missed 2", "live"]


@pytest.mark.asyncio
async def test_a_failed_inbox_write_is_repaired(fake, box, monkeypatch):
    (box / "inbox.jsonl").write_text(json.dumps({"id": "100000000000000060", "content": "before"}) + "\n", encoding="utf-8")
    real, failures = Inbox.record, [PermissionError("in use")]

    def record(self, entry):
        if failures:
            raise failures.pop()
        return real(self, entry)
    monkeypatch.setattr(Inbox, "record", record)
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "READY" in _log(box))
        fake.history = [_message("100000000000000061", "first"), _message("100000000000000062", "second")]
        for message in fake.history:
            await fake.say(message)
        await _until(lambda: len(_lines(box)) >= 3)
    assert [e["content"] for e in _lines(box)] == ["before", "first", "second"]


@pytest.mark.asyncio
async def test_a_missing_folder_stops_only_its_own_lead(fake, box, tmp_path, monkeypatch):
    gone = tmp_path / "gone"
    async with _Running(fake, monkeypatch, {"gone": (gone, OTHER_BOT), "scout": (box, BOT_ID)}) as run:
        await _until(lambda: "READY as Scout" in _log(box))
        assert not run.adapter.has_fatal_error


@pytest.mark.asyncio
async def test_repeating_failures_back_off(fake, box, monkeypatch):
    monkeypatch.setattr(mod, "BACKOFF_SECONDS", (0.05, 0.05, 30.0))
    fake.close_code = 4011
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "next try in 30 s" in _log(box))
        await asyncio.sleep(0.5)
        assert len(fake.logins) == 3


@pytest.mark.asyncio
async def test_a_first_message_sent_during_a_restart_is_not_lost(fake, box, monkeypatch):
    leads = {"scout": (box, BOT_ID)}
    async with _Running(fake, monkeypatch, leads, dm_user_ids=(USER["id"],)):
        await _until(lambda: (box / "inbox-dm.state.json").exists())
    assert not _lines(box) and not _lines(box, "inbox-dm.jsonl")
    later = str(discord.utils.time_snowflake(discord.utils.utcnow()) + (5_000 << 22))
    fake.history, fake.dm_history = [_message(later, "team")], [_dm(later, "private")]
    async with _Running(fake, monkeypatch, leads, dm_user_ids=(USER["id"],)):
        await _until(lambda: _lines(box) and _lines(box, "inbox-dm.jsonl"))
    assert [_lines(box)[0]["content"], _lines(box, "inbox-dm.jsonl")[0]["content"]] == ["team", "private"]


@pytest.mark.asyncio
async def test_one_unknown_dm_user_does_not_stop_the_lead(fake, box, monkeypatch):
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}, dm_user_ids=(STRANGER, USER["id"])):
        await _until(lambda: f"cannot open private messages with user {STRANGER}" in _log(box))
        await fake.say(_dm("100000000000000051", "private"))
        await _until(lambda: _lines(box, "inbox-dm.jsonl"))
        assert len(fake.logins) == 1


@pytest.mark.asyncio
async def test_a_post_in_flight_finishes_before_shutdown(fake, box, monkeypatch):
    fake.post_delay = 0.6
    (box / "outbox.jsonl").write_text(_row("once"), encoding="utf-8")
    for _ in range(2):
        async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
            await _until(lambda: fake.posts)
            await asyncio.sleep(0.2)
    assert [p["content"] for p in fake.posts] == ["once"]
    assert json.loads((box / "outbox.state.json").read_text(encoding="utf-8")) == {"sent": 1}


def _native(token=GOOD):
    from plugins.platforms.discord.adapter import DiscordAdapter
    return DiscordAdapter(PlatformConfig(enabled=True, token=token))


@pytest.mark.asyncio
async def test_a_bot_the_native_adapter_already_uses_is_never_connected(fake, box, monkeypatch):
    native = _native()
    assert native._acquire_platform_lock(mod.TOKEN_LOCK_SCOPE, GOOD, "Discord bot token")
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "Hermes itself uses this bot" in _log(box))
        await asyncio.sleep(0.3)
    (box / "bridge.log").unlink()
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):  # a config edit rebuilds the adapter
        await _until(lambda: "Hermes itself uses this bot" in _log(box))
        await asyncio.sleep(0.3)
    assert fake.logins == []


@pytest.mark.asyncio
async def test_the_mailbox_steps_back_when_the_native_adapter_connects_second(fake, box, monkeypatch):
    async with _Running(fake, monkeypatch, {"scout": (box, BOT_ID)}):
        await _until(lambda: "READY as Scout" in _log(box))
        assert _native()._acquire_platform_lock(mod.TOKEN_LOCK_SCOPE, GOOD, "Discord bot token")
        await _until(lambda: "Hermes itself uses this bot" in _log(box))
        await _until(lambda: fake.sockets[-1].closed)
        await asyncio.sleep(0.3)
        assert len(fake.logins) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("error, finished", [
    (aiohttp.ClientConnectionError(), False),
    (discord.HTTPException(SimpleNamespace(status=503, reason="down"), "down"), False),
    (discord.HTTPException(SimpleNamespace(status=404, reason="gone"), "gone"), True),
])
async def test_outage_keeps_the_line_for_later(box, error, finished):
    async def send(content, nonce):
        raise error
    client = SimpleNamespace(get_partial_messageable=lambda cid: SimpleNamespace(send=send))
    (box / "outbox.jsonl").write_text(_row("x"), encoding="utf-8")
    done, _ = await mod._Lead._post(client, discord, _mailbox(box).next_outbox_item())
    assert done is finished


def _mailbox(folder) -> Mailbox:
    return Mailbox("scout", folder, int(BOT_ID))


def _row(content: str) -> str:
    return json.dumps({"channel_id": CHANNEL, "content": content}) + "\n"


@pytest.mark.parametrize("text, expected", [
    (GOOD, GOOD), (f"\ufeffBot {GOOD}\r\n", GOOD), ("", ""), ("-----BEGIN PRIVATE KEY-----\nabc", ""), ("hello", ""),
    (JWT, ""), (_token(OTHER_BOT), ""), (GOOD + "c" * 5000, "")],
    ids=["token", "bom-and-prefix", "empty", "private-key", "text", "jwt", "other-bot", "too-long"])
def test_only_this_bots_token_is_ever_used(box, text, expected):
    (box / "token.txt").write_text(text, encoding="utf-8")
    assert _mailbox(box).read_token() == expected
    assert not text or text not in _log(box)


def test_outbox_waits_for_the_newline_and_numbers_each_line(box):
    mailbox, outbox = _mailbox(box), box / "outbox.jsonl"
    outbox.write_text(_row("one").rstrip(), encoding="utf-8")
    assert mailbox.next_outbox_item() is None
    outbox.write_text(_row("one") * 2, encoding="utf-8")
    first = mailbox.next_outbox_item()
    mailbox.mark_done(first)
    second = mailbox.next_outbox_item()
    mailbox.mark_done(second)
    assert (first.number, second.number) == (1, 2) and first.nonce != second.nonce and len(first.nonce) <= 25
    assert mailbox.next_outbox_item() is None
    assert _mailbox(box).next_outbox_item() is None  # the next gateway starts where this one stopped


def test_a_short_outbox_counts_as_new_only_when_it_stays_short(box):
    mailbox, outbox = _mailbox(box), box / "outbox.jsonl"
    outbox.write_text(_row("a") + _row("b"), encoding="utf-8")
    while item := mailbox.next_outbox_item():
        mailbox.mark_done(item)
    outbox.write_text("", encoding="utf-8")  # caught halfway through a rewrite
    assert mailbox.next_outbox_item() is None
    outbox.write_text(_row("a") + _row("b") + _row("c"), encoding="utf-8")
    assert mailbox.next_outbox_item().content == "c"
    outbox.write_text(_row("new file"), encoding="utf-8")
    assert mailbox.next_outbox_item() is None
    assert mailbox.next_outbox_item().content == "new file"


def test_a_posted_line_is_not_repeated_when_its_state_cannot_be_saved(box, monkeypatch):
    from plugins.platforms.discord_mailbox import mailbox as files

    (box / "outbox.jsonl").write_text(_row("a") + _row("b"), encoding="utf-8")
    mailbox, real = _mailbox(box), files.atomic_json_write

    def locked(*args, **kwargs):
        raise PermissionError("in use")
    monkeypatch.setattr(files, "atomic_json_write", locked)
    mailbox.mark_done(mailbox.next_outbox_item())
    assert mailbox.next_outbox_item().content == "b"
    monkeypatch.setattr(files, "atomic_json_write", real)
    mailbox.next_outbox_item()
    assert json.loads((box / "outbox.state.json").read_text(encoding="utf-8")) == {"sent": 1}


@pytest.mark.parametrize("bad", ["[" * 60_000, "x" * 70_000, "1" * 5_000], ids=["deep", "long", "number"])
def test_a_hostile_line_is_skipped_like_any_bad_line(box, bad):
    (box / "outbox.jsonl").write_text(bad + "\n" + _row("fine"), encoding="utf-8")
    mailbox = _mailbox(box)
    item = mailbox.next_outbox_item()
    assert item.problem
    mailbox.mark_done(item)
    assert mailbox.next_outbox_item().content == "fine"


def test_a_huge_outbox_is_not_read(box, monkeypatch):
    from plugins.platforms.discord_mailbox import mailbox as files

    monkeypatch.setattr(files, "MAX_OUTBOX_BYTES", 100)
    (box / "outbox.jsonl").write_text(_row("x" * 200), encoding="utf-8")
    assert _mailbox(box).next_outbox_item() is None
    assert "over 10 MB" in _log(box)


def test_links_to_other_files_are_refused(box, tmp_path):
    """Hard links: the kind an ordinary Windows account can make."""
    other = tmp_path / "other.txt"
    other.write_text(GOOD, encoding="utf-8")
    (box / "token.txt").unlink()
    for name in ("token.txt", "inbox.jsonl", "bridge.log"):
        os.link(other, box / name)
    mailbox = _mailbox(box)
    assert mailbox.read_token() == ""
    with pytest.raises(OSError, match="is a link"):
        mailbox.inbox.record({"id": "1"})
    assert other.read_text(encoding="utf-8") == GOOD


def test_a_folder_that_leads_elsewhere_is_refused(box, tmp_path):
    link = tmp_path / "link"
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(box), str(link))
    else:
        link.symlink_to(box, target_is_directory=True)
    assert _mailbox(link).read_token() == ""
    with pytest.raises(OSError, match="is a link"):
        _mailbox(link).inbox.record({"id": "1"})


def test_a_file_swapped_while_it_is_opened_is_refused(box, tmp_path, monkeypatch):
    other = tmp_path / "other.jsonl"
    other.write_text("mine", encoding="utf-8")
    (box / "inbox.jsonl").write_text("", encoding="utf-8")
    real = Path.open
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: real(other if self.name == "inbox.jsonl" else self, *a, **k))
    with pytest.raises(OSError, match="is a link"):
        _mailbox(box).inbox.record({"id": "1"})
    monkeypatch.undo()
    assert other.read_text(encoding="utf-8") == "mine"


def test_strange_numbers_in_the_inbox_are_ignored(box):
    (box / "inbox.jsonl").write_text('{"id": 1e999}\n{"id": "7"}\n', encoding="utf-8")
    inbox = _mailbox(box).inbox
    inbox.load_recent()
    assert inbox.newest() == 7


def test_a_lone_surrogate_still_makes_a_valid_inbox_line(box):
    assert _mailbox(box).inbox.record({"id": "5", "content": "a\ud800b"})
    assert json.loads((box / "inbox.jsonl").read_text(encoding="utf-8"))["content"] == "a\ud800b"


@pytest.mark.parametrize("extra, problem", [
    ({}, "guild_id"), ({"guild_id": GUILD}, "no leads"),
    ({"guild_id": GUILD, "leads": {"a": {"mailbox": "relative"}}}, "absolute"),
    ({"guild_id": GUILD, "leads": {"a": None}}, "absolute"),
    ({"guild_id": GUILD, "leads": {"a": {"mailbox": str(Path.cwd())}}}, "bot_id"),
    ({"guild_id": GUILD, "leads": {"a": {"mailbox": str(Path.cwd()), "bot_id": 1, "dm_user_ids": "all"}}}, "dm_user_ids")])
def test_bad_config_is_named(extra, problem):
    assert problem in mod._config_problem(extra)
    assert not mod.validate_config(PlatformConfig(enabled=True, extra=extra))


@pytest.mark.parametrize("folder, bot", [("SCOUT", OTHER_BOT), ("twin", BOT_ID)])
def test_two_leads_cannot_share_a_folder_or_a_bot(tmp_path, folder, bot):
    leads = {"a": {"mailbox": str(tmp_path / "scout"), "bot_id": BOT_ID},
             "b": {"mailbox": str(tmp_path / folder), "bot_id": int(bot)}}
    assert "shares a mailbox folder or a bot" in mod._config_problem({"guild_id": GUILD, "leads": leads})


def test_gateway_builds_it_from_config_yaml(box):
    from gateway.config import load_gateway_config
    from gateway.platform_registry import platform_registry
    from hermes_constants import get_hermes_home
    from hermes_cli.plugins import discover_plugins

    (get_hermes_home() / "config.yaml").write_text(json.dumps({"platforms": {"discord_mailbox": {
        "enabled": True, "extra": {"guild_id": GUILD, "leads": {"scout": {"mailbox": str(box), "bot_id": BOT_ID}}}}}}), encoding="utf-8")
    discover_plugins()
    config = load_gateway_config().platforms[Platform("discord_mailbox")]
    assert config.enabled
    adapter = platform_registry.create_adapter("discord_mailbox", config)
    assert type(adapter).__name__ == "DiscordMailboxAdapter"
