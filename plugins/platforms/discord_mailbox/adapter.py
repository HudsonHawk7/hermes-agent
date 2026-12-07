"""Discord bots for agents that run outside Hermes (README.md has the config and the file format).

This adapter never calls ``handle_message``, so a lead's messages start no Hermes turn, and ``send`` refuses, so
Hermes cannot deliver anything under a lead's name.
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

from .mailbox import Inbox, Mailbox, OutboxItem

logger = logging.getLogger(__name__)

TOKEN_POLL_SECONDS = 5.0
OUTBOX_POLL_SECONDS = 3.0
OUTBOX_RETRY_SECONDS = 30.0
CLAIM_CHECK_SECONDS = 30.0
SETTING_RETRY_SECONDS = 15 * 60.0  # a portal switch is off; Discord caps logins at 1000 a day
BACKOFF_SECONDS = (5.0, 15.0, 60.0, 300.0)
STABLE_SECONDS = 600.0
FINISH_POST_SECONDS = 3.0  # on shutdown; the gateway gives an adapter 5 s to disconnect
CATCH_UP_LIMIT = 1000  # messages per channel after a gap
CATCH_UP_OVERLAP = 60_000 << 22  # one minute of message ids: channels do not arrive in strict id order
TOKEN_LOCK_SCOPE = "discord-bot-token"  # shared with the native Discord adapter


class _TokenShared(Exception):
    """The native Discord adapter in this gateway uses the same bot."""


def _leads(extra: Optional[dict[str, Any]]) -> dict[str, Any]:
    leads = (extra or {}).get("leads")
    return leads if isinstance(leads, dict) else {}


def _config_problem(extra: Optional[dict[str, Any]]) -> str:
    """Why this config cannot run, or ""."""
    if not str((extra or {}).get("guild_id") or "").isdecimal():
        return "guild_id is missing"
    leads = _leads(extra)
    if not leads:
        return "no leads are configured"
    folders: set[str] = set()
    bots: set[str] = set()
    for name, lead in leads.items():
        lead = lead if isinstance(lead, dict) else {}
        folder, bot = str(lead.get("mailbox") or ""), str(lead.get("bot_id") or "")
        if not folder or not Path(folder).is_absolute():
            return f"lead '{name}' needs an absolute mailbox path"
        if not bot.isdecimal():
            return f"lead '{name}' needs its bot_id"
        dm_users = lead.get("dm_user_ids") or []
        if not isinstance(dm_users, list) or not all(str(user).isdecimal() for user in dm_users):
            return f"lead '{name}': dm_user_ids must be a list of user ids"
        if str(Path(folder)).casefold() in folders or bot in bots:
            return f"lead '{name}' shares a mailbox folder or a bot with another lead"
        folders.add(str(Path(folder)).casefold())
        bots.add(bot)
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


def _dm_channel_type() -> type:
    import discord
    return discord.DMChannel


class _Lead:
    """Keeps one lead's bot connected for as long as the adapter runs.

    Each connection has one inbox writer. If anything goes wrong in it, the connection is dropped and the next one
    catches up from what is really in the inbox, so a message is never skipped because a later one was written first.
    """

    def __init__(self, mailbox: Mailbox, guild_id: int, dm_users: frozenset[int] = frozenset()):
        self.mailbox = mailbox
        self.guild_id = guild_id
        self.dm_users = dm_users
        self._rejected = ""

    async def run(self) -> None:
        failures = 0
        while True:
            wait, started = TOKEN_POLL_SECONDS, time.monotonic()
            try:
                token = await asyncio.to_thread(self.mailbox.read_token)
                if token and token != self._rejected:
                    wait = await self._hold_connection(token)
            except Exception as exc:
                failures = 0 if time.monotonic() - started >= STABLE_SECONDS else failures
                wait = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS) - 1)]
                failures += 1
                await self._log(f"connection lost ({type(exc).__name__}); next try in {wait:.0f} s")
                logger.debug("[discord_mailbox:%s] connection error", self.mailbox.name, exc_info=True)
            await asyncio.sleep(wait)

    async def _log(self, message: str) -> None:
        await asyncio.to_thread(self.mailbox.log, message)

    def _claim(self, token: str) -> bool:
        """Take or refresh the machine-wide lock on this token; False when another gateway holds it.

        The lock always lets its own process in, so the record it returns is what shows the native adapter. It is
        never released here: that would drop the native adapter's hold, and it lapses when the gateway exits.
        """
        from gateway.status import acquire_scoped_lock

        acquired, previous = acquire_scoped_lock(TOKEN_LOCK_SCOPE, token, metadata={"platform": "discord_mailbox"})
        owner = ((previous or {}).get("metadata") or {}).get("platform")
        if acquired and owner not in (None, "discord_mailbox"):
            # Taking the lock replaced the native adapter's mark; put it back, or the next look would miss it.
            acquire_scoped_lock(TOKEN_LOCK_SCOPE, token, metadata=previous["metadata"])
            raise _TokenShared
        return acquired

    async def _hold_connection(self, token: str) -> float:
        """Connect and stay connected. Returns how long to wait when Discord refuses; raises when the link drops."""
        import discord

        try:
            if not await asyncio.to_thread(self._claim, token):
                await asyncio.to_thread(self.mailbox.log_once, "another Hermes gateway uses this bot; waiting")
                return BACKOFF_SECONDS[2]
            await asyncio.to_thread(self.mailbox.inbox.load_recent)
            await asyncio.to_thread(self.mailbox.dms.load_recent)
            await self._run_client(discord, token)
            return BACKOFF_SECONDS[0]
        except _TokenShared:
            self._rejected = token
            await self._log("Hermes itself uses this bot for Discord, so this mailbox is off; "
                            "remove the bot from one of them and restart the gateway")
        except discord.LoginFailure:
            self._rejected = token
            await self._log("Discord rejected the token (401); waiting for a new one")
        except discord.PrivilegedIntentsRequired:
            await self._log("Message Content Intent is off for this bot (Developer Portal > Bot)")
            return SETTING_RETRY_SECONDS
        except discord.ConnectionClosed as exc:
            if exc.code != 4004:
                raise
            self._rejected = token
            await self._log("the token was reset (4004); waiting for a new one")
        return TOKEN_POLL_SECONDS

    async def _run_client(self, discord, token: str) -> None:
        arrivals: asyncio.Queue = asyncio.Queue()
        ready, stop = asyncio.Event(), asyncio.Event()
        async with self._build_client(discord, arrivals, ready) as client:
            outbox = asyncio.create_task(self._send_outbox(client, discord, ready, stop))
            tasks = [
                asyncio.create_task(client.start(token)), outbox, asyncio.create_task(self._watch_claim(token)),
                asyncio.create_task(self._write_inbox(client, discord, arrivals, ready))]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                stop.set()
                if ready.is_set():
                    await asyncio.wait([outbox], timeout=FINISH_POST_SECONDS)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    def _build_client(self, discord, arrivals: asyncio.Queue, ready: asyncio.Event):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.message_content = True
        intents.dm_messages = bool(self.dm_users)
        client = discord.Client(
            intents=intents, max_messages=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True))

        # These handlers run in arrival order up to their first await, so the queue keeps Discord's order.
        @client.event
        async def on_connect():  # a new session (not a resumed one): there may be a gap before it
            ready.clear()
            arrivals.put_nowait(None)

        @client.event
        async def on_message(message):
            if self._inbox_for(message, client.user) is not None:
                arrivals.put_nowait(message)

        @client.event
        async def on_ready():
            ready.set()
            await self._log(f"READY as {client.user.name} ({client.user.id}) through Hermes")

        return client

    def _inbox_for(self, message, me) -> Optional[Inbox]:
        """Server messages and private ones go to different files; anything else is not recorded."""
        if message.guild is not None:
            return self.mailbox.inbox if message.guild.id == self.guild_id else None
        private = isinstance(message.channel, _dm_channel_type())
        return self.mailbox.dms if private and message.author.id in {*self.dm_users, me.id} and self.dm_users else None

    async def _watch_claim(self, token: str) -> None:
        while True:
            await asyncio.sleep(CLAIM_CHECK_SECONDS)
            if not await asyncio.to_thread(self._claim, token):
                raise ConnectionError("another gateway took this bot")

    async def _write_inbox(self, client, discord, arrivals: asyncio.Queue, ready: asyncio.Event) -> None:
        while True:
            message = await arrivals.get()
            if message is None:
                await ready.wait()
                await self._catch_up(client, discord)
            else:
                await asyncio.to_thread(self._inbox_for(message, client.user).record, _inbox_entry(message))

    async def _catch_up(self, client, discord) -> None:
        """Record what was posted while this bot was offline, oldest first."""
        guild = client.get_guild(self.guild_id)
        if guild is None:
            await self._log("this bot is not in the configured server")
        elif guild.unavailable:
            raise ConnectionError("the server is unavailable")
        else:
            await self._fill_gap(discord, self.mailbox.inbox, [
                *guild.text_channels, *guild.voice_channels, *guild.stage_channels, *guild.threads])
        if self.dm_users:
            await self._fill_gap(discord, self.mailbox.dms, await self._dm_channels(client, discord))

    async def _dm_channels(self, client, discord) -> list:
        channels = []
        for user in sorted(self.dm_users):
            try:
                channels.append(await client.create_dm(discord.Object(user)))
            except discord.HTTPException as exc:
                if exc.status in (401, 429) or exc.status >= 500:
                    raise
                await self._log(f"cannot open private messages with user {user}: Discord answered {exc.status}")
        return channels

    async def _fill_gap(self, discord, inbox: Inbox, channels: list) -> None:
        if not inbox.newest():  # a new inbox starts from now
            await asyncio.to_thread(inbox.start_from, discord.utils.time_snowflake(discord.utils.utcnow()))
            return
        after = max(inbox.newest() - CATCH_UP_OVERLAP, 0)
        missed = []
        for channel in channels:
            if getattr(channel, "last_message_id", None) is not None and channel.last_message_id <= after:
                continue
            try:
                found = [m async for m in channel.history(
                    after=discord.Object(after), limit=CATCH_UP_LIMIT, oldest_first=True)]
            except (discord.Forbidden, discord.NotFound):  # any other failure drops the connection and tries again
                await self._log(f"cannot read missed messages in channel {channel.id}; the bot needs Read Message History")
                continue
            if len(found) == CATCH_UP_LIMIT:
                await self._log(f"channel {channel.id} had more than {CATCH_UP_LIMIT} missed messages; some are left out")
            missed += found
        written = 0
        for message in sorted(missed, key=lambda m: m.id):
            written += await asyncio.to_thread(inbox.record, _inbox_entry(message))
        if written:
            await self._log(f"caught up on {written} messages posted while offline ({inbox.path.name})")

    async def _send_outbox(self, client, discord, ready: asyncio.Event, stop: asyncio.Event) -> None:
        await ready.wait()
        while not stop.is_set():
            wait = OUTBOX_POLL_SECONDS
            try:
                item = await asyncio.to_thread(self.mailbox.next_outbox_item)
            except (OSError, ValueError) as exc:
                await asyncio.to_thread(self.mailbox.log_once, f"outbox stopped: {exc}")
                item = None
            if item is not None:
                finished, note = await self._post(client, discord, item)
                if finished:
                    await asyncio.to_thread(self.mailbox.mark_done, item)
                await self._log(f"outbox line {item.number} {note}")
                if finished and not item.problem:
                    continue
                wait = OUTBOX_POLL_SECONDS if finished else OUTBOX_RETRY_SECONDS
            try:
                await asyncio.wait_for(stop.wait(), wait)
            except TimeoutError:
                pass

    @staticmethod
    async def _post(client, discord, item: OutboxItem) -> tuple[bool, str]:
        """Whether the line is finished (posted, or skipped for good), and what to log about it."""
        if item.problem:
            return True, f"skipped: {item.problem}"
        try:
            sent = await client.get_partial_messageable(item.channel_id).send(item.content, nonce=item.nonce)
        except discord.HTTPException as exc:
            if exc.status in (401, 429) or exc.status >= 500:
                return False, f"not posted yet: Discord answered {exc.status}; will retry"
            return True, f"skipped: Discord answered {exc.status} {exc.text}".strip()
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            return False, f"not posted yet: {type(exc).__name__}; will retry"
        return True, f"posted to {item.channel_id} as {sent.id}"


class DiscordMailboxAdapter(BasePlatformAdapter):
    def __init__(self, config: PlatformConfig):
        super().__init__(config=config, platform=Platform("discord_mailbox"))
        self._tasks: list[asyncio.Task] = []

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        extra = self.config.extra or {}
        problem = _config_problem(extra)
        if problem:
            self._set_fatal_error("discord_mailbox_config", problem, retryable=False)
            return False
        for name, lead in _leads(extra).items():
            token_file = Path(lead["token_file"]) if lead.get("token_file") else None
            mailbox = Mailbox(str(name), Path(lead["mailbox"]), int(lead["bot_id"]), token_file)
            dm_users = frozenset(int(user) for user in lead.get("dm_user_ids") or [])
            runner = _Lead(mailbox, int(extra["guild_id"]), dm_users)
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
