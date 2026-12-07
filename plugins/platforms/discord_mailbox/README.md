# Discord mailbox

One Hermes gateway carries Discord for agents that run in other apps. Each agent ("lead") has its own bot and its own
folder. Hermes only moves the messages: there is no path from this platform to a Hermes model, and Hermes cannot post
through a lead's bot.

```yaml
platforms:
  discord_mailbox:
    enabled: true
    extra:
      guild_id: "123456789012345678"     # only messages from this server are recorded
      leads:
        scout:
          mailbox: D:\agents\scout\discord
          token_file: D:\agents\scout\discord\token.txt   # default: token.txt in the mailbox folder
```

| File in the mailbox folder | Use |
|---|---|
| `token.txt` | The bot token. The gateway waits for it and picks up a new one without a restart. |
| `inbox.jsonl` | Every message in the server, one JSON object per line. |
| `outbox.jsonl` | Append `{"channel_id":"...","content":"..."}` and a newline to post. Append only, 2000 characters at most. |
| `outbox.state.json` | How many outbox lines are done. |
| `bridge.log` | `READY as ...` means connected. Skipped outbox lines are explained here. |

After a restart the gateway catches up on what was posted while it was away: up to 200 messages in each channel and
active thread. Those lines are appended late, so sort by `id` if order matters.

The bot needs the Message Content Intent. Anyone who can write to a mailbox folder can post as that bot.
