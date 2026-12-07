"""Discord bots for agents that run outside Hermes (README.md has the config and the file format).

Deliberately one-way glass: this adapter never calls ``handle_message``, so no Hermes model can read or answer a
lead's messages, and ``send`` refuses, so no Hermes agent or cron job can post under a lead's name.
"""

import asyncio
import importlib.util
import logging
import time
from pathlib import Path
from typing import Any, Optional

import aiohttp

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from gateway.platforms.helpers import MessageDeduplicator

from .mailbox import Mailbox, OutboxItem

logger = logging.getLogger(__name__)

TOKEN_POLL_SECONDS = 5.0
OUTBOX_POLL_SECONDS = 3.0
SETTING_RETRY_SECONDS = 15 * 60.0  # a portal switch is off; Discord caps logins at 1000 a day
BACKOFF_SECONDS = (5.0, 15.0, 60.0, 300.0)
STABLE_SECONDS = 600.0
CATCH_UP_LIMIT = 200  # messages per channel after a gap
TOKEN_LOCK_SCOPE = "discord-bot-token"  # shared with the native Discord adapter: one token, one connection


def _leads(extra: Optional[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    leads = (extra or {}).get("leads")
    return leads if isinstance(leads, dict) else {}


def _config_problem(extra: Optional[dict[str, Any]]) -> str:
    """Why this config cannot run, or ""."""
    if not str((extra or {}).get("guild_id") or "").isdigit():
        return "guild_id is missing"
    leads = _leads(extra)
    if not leads:
        return "no leads are configured"
    seen: set[str] = set()
    for name, lead in leads.items():
        folder = str((lead or {}).get("mailbox") or "") if isinstance(lead, dict) else ""
        if not folder or not Path(folder).is_absolute():
            return f"lead '{name}' needs an absolute mailbox path"
        key = str(Path(folder)).casefold()
        if key in seen:
            return f"lead '{name}' shares a mailbox folder with another lead"
        seen.add(key)
    return ""


def check_requirements() -> bool:
    return importlib.util.find_spec("discord") is not None


def ensure_requirements() -> bool:
    if not check_requirements():
        try:
            from pm import ensure_import
            ensure_import("discord")
        except Exception as exc:
            logger.warning("[discord_mailbox] cannot install discord.py: %s", exc)
        importlib.invalidate_caches()
    return check_requirements()


def validate_config(config) -> bool:
    problem = _config_problem(getattr(config, "extra", None))
    if problem:
        logger.error("[discord_mailbox] %s", problem)
    return not problem


def is_connected(config) -> bool:
    return not _config_problem(getattr(config, "extra", None))


def _inbox_entry(message) -> dict[str, Any]:
    reference = message.reference
    return {
        "ts": message.created_at.isoformat(),
        "id": str(message.id),
        "channel_id": str(message.channel.id),
        "author": message.author.name,
        "author_id": str(message.author.id),
        "bot": bool(message.author.bot or message.webhook_id),
        "content": message.content,
        "mentions": [str(user.id) for user in message.mentions],
        "reply_to": str(reference.message_id) if reference and reference.message_id else None,
        "attachments": [{"name": a.filename, "url": a.url} for a in message.attachments],
    }


class _Lead:
    """Keeps one lead's bot connected for as long as the adapter runs."""

    def __init__(self, mailbox: Mailbox, guild_id: int):
        self.mailbox = mailbox
        self.guild_id = guild_id
        self._rejected = ""
        self._inbox_lock = asyncio.Lock()
        self._seen = MessageDeduplicator(max_size=5000, ttl_seconds=3600)
        self._newest = 0
        self._gap_after = 0  # catch up from this message id once ready; 0 = nothing missed

    async def run(self) -> None:
        failures = 0
        while True:
            token = await asyncio.to_thread(self.mailbox.read_token)
            if not token or token == self._rejected:
                await asyncio.sleep(TOKEN_POLL_SECONDS)
                continue
            started = time.monotonic()
            try:
                wait = await self._hold_connection(token)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures = 0 if time.monotonic() - started >= STABLE_SECONDS else failures
                wait = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS) - 1)]
                failures += 1
                await self._log(f"connection lost ({type(exc).__name__}); next try in {wait:.0f} s")
                logger.debug("[discord_mailbox:%s] connection error", self.mailbox.name, exc_info=True)
            await asyncio.sleep(wait)

    async def _log(self, message: str) -> None:
        await asyncio.to_thread(self.mailbox.log, message)

    async def _hold_connection(self, token: str) -> float:
        """Connect and stay connected. Returns how long to wait when Discord refuses; raises when the link drops."""
        import discord
        from gateway.status import acquire_scoped_lock
        from gateway.status_scoped_locks import release_scoped_lock

        acquired, _ = acquire_scoped_lock(TOKEN_LOCK_SCOPE, token, metadata={"platform": "discord_mailbox"})
        if not acquired:
            await asyncio.to_thread(self.mailbox.log_once, "another Hermes connection already uses this bot token; waiting")
            return BACKOFF_SECONDS[2]
        self._newest = max(self._newest, await asyncio.to_thread(self.mailbox.last_inbox_id))
        self._gap_after = self._newest
        client = self._build_client(discord)
        outbox = asyncio.create_task(self._outbox_loop(client, discord))
        try:
            async with client:
                await client.start(token)
            return BACKOFF_SECONDS[0]
        except discord.LoginFailure:
            self._rejected = token
            await self._log("Discord rejected the token (401); waiting for a new one")
            return 0.0
        except discord.PrivilegedIntentsRequired:
            await self._log("Message Content Intent is off for this bot (Developer Portal > Bot)")
            return SETTING_RETRY_SECONDS
        except discord.ConnectionClosed as exc:
            if exc.code != 4004:
                raise
            self._rejected = token
            await self._log("the token was reset (4004); waiting for a new one")
            return 0.0
        finally:
            outbox.cancel()
            await asyncio.gather(outbox, return_exceptions=True)
            release_scoped_lock(TOKEN_LOCK_SCOPE, token)

    def _build_client(self, discord):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.message_content = True
        client = discord.Client(
            intents=intents, max_messages=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))

        @client.event
        async def on_ready():
            await self._log(f"READY as {client.user.name} ({client.user.id}) through Hermes")
            await self._catch_up(client, discord)

        @client.event
        async def on_disconnect():
            self._gap_after = self._gap_after or self._newest

        @client.event
        async def on_resumed():  # Discord replays what a resumed session missed
            self._gap_after = 0

        @client.event
        async def on_message(message):
            await self.record(message)

        return client

    async def record(self, message) -> None:
        if message.guild is None or message.guild.id != self.guild_id:
            return
        async with self._inbox_lock:  # keeps arrival order across threads
            if self._seen.is_duplicate(str(message.id)):
                return
            self._newest = max(self._newest, message.id)
            try:
                await asyncio.to_thread(self.mailbox.append_inbox, _inbox_entry(message))
            except OSError as exc:
                logger.error("[discord_mailbox:%s] message %s not recorded: %s", self.mailbox.name, message.id, exc)

    async def _catch_up(self, client, discord) -> None:
        """Record what was posted while this bot was offline, oldest first."""
        after, self._gap_after = self._gap_after, 0
        guild = client.get_guild(self.guild_id)
        if not after or guild is None:
            return
        missed = []
        for channel in [*guild.text_channels, *guild.threads]:
            if (channel.last_message_id or 0) <= after:
                continue
            try:
                missed += [m async for m in channel.history(
                    after=discord.Object(after), limit=CATCH_UP_LIMIT, oldest_first=True)]
            except (discord.HTTPException, aiohttp.ClientError, OSError) as exc:
                await self._log(f"could not catch up on {channel.id}: {type(exc).__name__}")
        for message in sorted(missed, key=lambda m: m.id):
            await self.record(message)
        if missed:
            await self._log(f"caught up on {len(missed)} messages posted while offline")

    async def _outbox_loop(self, client, discord) -> None:
        while True:
            await asyncio.sleep(OUTBOX_POLL_SECONDS)
            if not client.is_ready():
                continue
            try:
                while (item := await asyncio.to_thread(self.mailbox.next_outbox_item)) and await self._post(
                        client, discord, item):
                    await asyncio.to_thread(self.mailbox.mark_done, item)
            except Exception as exc:
                await asyncio.to_thread(self.mailbox.log_once, f"outbox stopped: {exc}; will retry")

    async def _post(self, client, discord, item: OutboxItem) -> bool:
        """True when the line is finished (posted, or skipped for good); False to try it again later."""
        problem = item.problem
        if not problem:
            try:
                sent = await client.get_partial_messageable(item.channel_id).send(item.content, nonce=item.nonce)
                await self._log(f"outbox line {item.number} posted to {item.channel_id} as {sent.id}")
                return True
            except discord.HTTPException as exc:
                if exc.status in (401, 429) or exc.status >= 500:
                    await self._log(f"outbox line {item.number}: Discord answered {exc.status}; will retry")
                    return False
                problem = f"Discord answered {exc.status} {exc.text}".strip()
            except (TimeoutError, aiohttp.ClientError, OSError) as exc:
                await self._log(f"outbox line {item.number}: {type(exc).__name__}; will retry")
                return False
        await self._log(f"outbox line {item.number} skipped: {problem}")
        return True


class DiscordMailboxAdapter(BasePlatformAdapter):
    def __init__(self, config: PlatformConfig):
        super().__init__(config=config, platform=Platform("discord_mailbox"))
        self._tasks: list[asyncio.Task] = []

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        extra = self.config.extra or {}
        problem = _config_problem(extra)
        if not problem:
            missing = [name for name, lead in _leads(extra).items() if not Path(lead["mailbox"]).is_dir()]
            problem = f"mailbox folder not found for: {', '.join(missing)}" if missing else ""
        if problem:
            self._set_fatal_error("discord_mailbox_config", problem, retryable=False)
            return False
        for name, lead in _leads(extra).items():
            token_file = Path(lead["token_file"]) if lead.get("token_file") else None
            runner = _Lead(Mailbox(str(name), Path(lead["mailbox"]), token_file), int(extra["guild_id"]))
            self._tasks.append(asyncio.create_task(runner.run(), name=f"discord_mailbox:{name}"))
        self._mark_connected()
        self._wire_plugin_handlers(None)
        return True

    async def disconnect(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._mark_disconnected()

    async def send(self, chat_id: str, content: str, reply_to: Optional[str] = None,
                   metadata: Optional[dict[str, Any]] = None) -> SendResult:
        return SendResult(success=False, error="discord_mailbox bots belong to agents outside Hermes; "
                                               "Hermes cannot post through them")

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {"name": chat_id, "type": "channel"}


def register(ctx) -> None:
    ctx.register_platform(
        name="discord_mailbox", label="Discord mailbox", adapter_factory=DiscordMailboxAdapter,
        check_fn=check_requirements, ensure_deps_fn=ensure_requirements,
        validate_config=validate_config, is_connected=is_connected,
        install_hint="Hermes installs discord.py on first use", emoji="📬",
        dashboard_description="Carry Discord for agents that run outside Hermes, through inbox and outbox files.",
        allow_update_command=False)
