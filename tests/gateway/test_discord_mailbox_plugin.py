"""Discord mailbox platform: the real discord.py client against a fake Discord on localhost.

The contract that matters most: a lead's messages never reach a Hermes model, and Hermes never posts as a lead.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("discord")

import aiohttp
import discord
import yarl
from aiohttp import web

from gateway.config import Platform, PlatformConfig
from plugins.platforms.discord_mailbox import adapter as mod
from plugins.platforms.discord_mailbox.mailbox import Mailbox

GUILD, CHANNEL, OTHER_GUILD = "100000000000000001", "100000000000000002", "100000000000000009"
BOT_ID = "100000000000000003"
GOOD = "A" * 24 + "." + "b" * 6 + "." + "c" * 30
BAD = "Z" * 24 + "." + "b" * 6 + "." + "c" * 30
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

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/users/@me", self.me)
        app.router.add_get("/api/oauth2/applications/@me", self.application)
        app.router.add_get("/api/channels/{id}/messages", self.get_history)
        app.router.add_post("/api/channels/{id}/messages", self.post)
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
        after = int(request.query.get("after", 0))
        found = [m for m in self.history if int(m["id"]) > after]
        return _json(sorted(found, key=lambda m: -int(m["id"])))

    async def post(self, request):
        body = await request.json()
        if self.refuse_content and body["content"] == self.refuse_content:
            return _json({"message": "Missing Access", "code": 50001}, status=403)
        self.posts.append({"channel": request.match_info["id"], **body})
        return _json(_message(str(200000000000000000 + len(self.posts)), body["content"], author=BOT))

    async def gateway(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"op": 10, "d": {"heartbeat_interval": 40000}})
        async for frame in ws:
            data = json.loads(frame.data)
            if data["op"] != 2:
                continue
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
def fake(monkeypatch):
    monkeypatch.setattr(mod, "TOKEN_POLL_SECONDS", 0.05)
    monkeypatch.setattr(mod, "OUTBOX_POLL_SECONDS", 0.05)
    monkeypatch.setattr(mod, "BACKOFF_SECONDS", (0.05,) * 4)
    return FakeDiscord()


class _Running:
    """The adapter, connected, with a trap on the one call that would hand a message to a model."""

    def __init__(self, fake, monkeypatch, leads: dict):
        self.fake, self.monkeypatch, self.handled = fake, monkeypatch, []
        self.adapter = mod.DiscordMailboxAdapter(PlatformConfig(enabled=True, extra={
            "guild_id": GUILD, "leads": {name: {"mailbox": str(folder)} for name, folder in leads.items()}}))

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
    async with _Running(fake, monkeypatch, {"scout": box}) as run:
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


@pytest.mark.asyncio
async def test_a_refused_line_is_skipped_and_the_next_one_still_posts(fake, box, monkeypatch):
    fake.refuse_content = "no access"
    rows = ["{broken", json.dumps({"channel_id": int(CHANNEL), "content": "number id"}),
            json.dumps({"channel_id": CHANNEL, "content": "no access"}),
            json.dumps({"channel_id": CHANNEL, "content": "fine"})]
    (box / "outbox.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    async with _Running(fake, monkeypatch, {"scout": box}):
        await _until(lambda: "outbox line 4 posted" in _log(box))
    log = _log(box)
    assert "line 1 skipped: not valid JSON" in log and "line 2 skipped: channel_id" in log
    assert "line 3 skipped: Discord answered 403 Missing Access" in log
    assert [p["content"] for p in fake.posts] == ["fine"]


@pytest.mark.asyncio
async def test_rejected_token_is_tried_once_and_a_new_one_is_picked_up(fake, box, monkeypatch):
    (box / "token.txt").write_text(BAD, encoding="utf-8")
    async with _Running(fake, monkeypatch, {"scout": box}):
        await _until(lambda: "rejected the token (401)" in _log(box))
        await asyncio.sleep(0.3)
        assert fake.logins == [f"Bot {BAD}"]
        (box / "token.txt").write_text(GOOD, encoding="utf-8")
        await _until(lambda: "READY as Scout" in _log(box))


@pytest.mark.asyncio
@pytest.mark.parametrize("code, expected", [(4014, "Message Content Intent is off"), (4004, "the token was reset")])
async def test_fatal_gateway_codes_do_not_burn_logins(fake, box, monkeypatch, code, expected):
    fake.close_code = code
    async with _Running(fake, monkeypatch, {"scout": box}):
        await _until(lambda: expected in _log(box))
        await asyncio.sleep(0.3)
        assert len(fake.logins) == 1


@pytest.mark.asyncio
async def test_messages_posted_while_offline_are_caught_up_once(fake, box, monkeypatch):
    old, missed = _message("100000000000000060", "before"), [
        _message("100000000000000061", "missed 1"), _message("100000000000000062", "missed 2")]
    (box / "inbox.jsonl").write_text(json.dumps({"id": old["id"], "content": "before"}) + "\n", encoding="utf-8")
    fake.history = [old, *missed]
    async with _Running(fake, monkeypatch, {"scout": box}):
        await _until(lambda: "caught up on 2 messages" in _log(box))
        await fake.say(missed[1])
        await fake.say(_message("100000000000000063", "live"))
        await _until(lambda: len(_lines(box)) >= 4)
    assert [e["content"] for e in _lines(box)] == ["before", "missed 1", "missed 2", "live"]


@pytest.mark.asyncio
async def test_one_token_gets_one_connection(fake, box, tmp_path, monkeypatch):
    twin = tmp_path / "twin"
    twin.mkdir()
    (twin / "token.txt").write_text(GOOD, encoding="utf-8")
    monkeypatch.setattr("gateway.status.acquire_scoped_lock", _one_holder(held := set()))
    monkeypatch.setattr("gateway.status_scoped_locks.release_scoped_lock", lambda scope, token: held.discard(token))
    async with _Running(fake, monkeypatch, {"scout": box, "twin": twin}):
        await _until(lambda: "READY as Scout" in _log(box) + _log(twin))
        await _until(lambda: "already uses this bot token" in _log(box) + _log(twin))
        assert len(fake.logins) == 1
    assert held == set()


def _one_holder(held: set):
    def acquire(scope, token, metadata=None):
        assert scope == "discord-bot-token"  # the native Discord adapter's scope
        if token in held:
            return False, {}
        held.add(token)
        return True, None
    return acquire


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
    mailbox = Mailbox("scout", box)
    (box / "outbox.jsonl").write_text(json.dumps({"channel_id": CHANNEL, "content": "x"}) + "\n", encoding="utf-8")
    lead = mod._Lead(mailbox, int(GUILD))
    assert await lead._post(client, discord, mailbox.next_outbox_item()) is finished


@pytest.mark.parametrize("text, expected", [
    (GOOD, GOOD), (f"\ufeffBot {GOOD}\r\n", GOOD), ("", ""), ("-----BEGIN PRIVATE KEY-----\nabc", ""), ("hello", "")])
def test_only_a_bot_token_is_ever_used(box, text, expected):
    (box / "token.txt").write_text(text, encoding="utf-8")
    assert Mailbox("scout", box).read_token() == expected
    assert "PRIVATE KEY" not in _log(box)


def test_outbox_waits_for_the_newline_and_survives_a_fresh_file(box):
    mailbox, outbox = Mailbox("scout", box), box / "outbox.jsonl"
    row = json.dumps({"channel_id": CHANNEL, "content": "one"})
    outbox.write_text(row, encoding="utf-8")
    assert mailbox.next_outbox_item() is None
    outbox.write_text(row + "\n" + row + "\n", encoding="utf-8")
    first = mailbox.next_outbox_item()
    mailbox.mark_done(first)
    second = mailbox.next_outbox_item()
    mailbox.mark_done(second)
    assert (first.number, second.number) == (1, 2) and first.nonce != second.nonce and len(first.nonce) <= 25
    assert mailbox.next_outbox_item() is None
    outbox.write_text(json.dumps({"channel_id": CHANNEL, "content": "new file"}) + "\n", encoding="utf-8")
    assert mailbox.next_outbox_item().content == "new file"


def test_a_linked_file_is_refused(box, tmp_path):
    target = tmp_path / "private.txt"
    target.write_text("mine", encoding="utf-8")
    try:
        (box / "inbox.jsonl").symlink_to(target)
    except OSError:
        pytest.skip("this account cannot create symlinks")
    with pytest.raises(OSError, match="is a link"):
        Mailbox("scout", box).append_inbox({"id": "1"})
    assert target.read_text(encoding="utf-8") == "mine"


@pytest.mark.parametrize("extra, problem", [
    ({}, "guild_id"), ({"guild_id": GUILD}, "no leads"),
    ({"guild_id": GUILD, "leads": {"a": {"mailbox": "relative"}}}, "absolute"),
    ({"guild_id": GUILD, "leads": {"a": None}}, "absolute")])
def test_bad_config_is_named(extra, problem):
    assert problem in mod._config_problem(extra)
    assert not mod.validate_config(PlatformConfig(enabled=True, extra=extra))


def test_two_leads_cannot_share_a_folder(box):
    leads = {"a": {"mailbox": str(box)}, "b": {"mailbox": str(box).upper()}}
    assert "shares a mailbox" in mod._config_problem({"guild_id": GUILD, "leads": leads})


def test_gateway_builds_it_from_config_yaml(box):
    from gateway.config import load_gateway_config
    from gateway.platform_registry import platform_registry
    from hermes_constants import get_hermes_home
    from hermes_cli.plugins import discover_plugins

    (get_hermes_home() / "config.yaml").write_text(json.dumps({"platforms": {"discord_mailbox": {
        "enabled": True, "extra": {"guild_id": GUILD, "leads": {"scout": {"mailbox": str(box)}}}}}}), encoding="utf-8")
    discover_plugins()
    config = load_gateway_config().platforms[Platform("discord_mailbox")]
    assert config.enabled
    adapter = platform_registry.create_adapter("discord_mailbox", config)
    assert type(adapter).__name__ == "DiscordMailboxAdapter"
