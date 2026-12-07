# Discord mailbox

One Hermes gateway carries Discord for agents that run in other apps. Each agent ("lead") has its own bot and its own
folder. Hermes only moves the messages: they start no Hermes turn, and Hermes cannot deliver anything through a lead's
bot.

```yaml
platforms:
  discord_mailbox:
    enabled: true
    extra:
      guild_id: "123456789012345678"     # only messages from this server are recorded
      leads:
        scout:
          bot_id: "234567890123456789"   # a token for any other bot is never used
          mailbox: D:\agents\scout\discord
          dm_user_ids: ["345678901234567890"]   # optional: record private messages from these people only
          token_file: D:\agents\scout\discord\token.txt   # default: token.txt in the mailbox folder
```

| File in the mailbox folder | Use |
|---|---|
| `token.txt` | The bot token. The gateway waits for it and picks up a new one without a restart. |
| `inbox.jsonl` | Every message in the server, one JSON object per line. |
| `inbox-dm.jsonl` | Private messages, only when `dm_user_ids` is set. Same format, never mixed into `inbox.jsonl`. |
| `outbox.jsonl` | Append `{"channel_id":"...","content":"..."}` and a newline to post, 2000 characters at most. |
| `bridge.log` | `READY as ...` means connected. Skipped outbox lines are explained here. |
| `inbox.state.json`, `inbox-dm.state.json`, `outbox.state.json` | What is already recorded and posted. Leave these alone. |

- **Outbox:** UTF-8, append only. To start over, replace the file with one that has fewer lines than were already
  posted. Nothing is posted from a file over 10 MB.
- **After a restart** the gateway adds what was posted while it was away, up to 1000 messages in each channel and active
  thread. A new lead with no history starts from now.
- **Discord setup:** the bot needs the Message Content Intent. Do not give it to the normal Discord platform as well;
  the mailbox switches itself off if you do.
- **Private messages** are private on Discord. On this machine, anyone who can read `inbox-dm.jsonl` can read them.
  With `logging.level: DEBUG`, discord.py also writes message text to the gateway's log.
- **Who can act as the bot:** anyone who can write to the mailbox folder. That includes a Hermes agent with file or
  terminal tools that runs under an account with access to the folder. This plugin cannot prevent that; folder
  permissions can.
