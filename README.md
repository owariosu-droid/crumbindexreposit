# Crumbindex on macOS

Keep the existing Discord application, token, server installation and permissions. Only one copy should run. The following uses the same Mac and default database filename. For a new Mac, transfer the stopped bot's .env and SQLite backup privately first.

## Two Macs

Run the bot, Python tests and SQLite on the Air. Run only Ollama on the M5. Use llama3.2:3b initially. Skip Ollama installation and model commands on the Air.

1. On the M5, open Ollama with cloud and network exposure disabled. Enable Remote Login in System Settings → General → Sharing for your account only. This enables SSH access to the Mac. Leave full disk access off. Run the following to display the tunnel command and the SSH host fingerprint.

```sh
echo "bash tunnel.sh $(whoami)@$(scutil --get LocalHostName).local"
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

2. On the Air, follow the preparation steps below through both Python tests. In the cloned folder run the tunnel command printed on the M5. Verify the ED25519 fingerprint before accepting. Enter your M5 login password only at the SSH prompt. Leave this Terminal open. The tunnel retries on disconnect and may need the password again. If the port is occupied, stop and identify the listener before using the bot.
3. In another Air Terminal run the following before switching bots.

```sh
cd "$HOME/crumbindexreposit"
curl --noproxy '*' -fsS http://127.0.0.1:11434/api/tags
```

Confirm llama3.2:3b appears. Continue with **Switch once** below on the Air. Set OLLAMA_MODEL=llama3.2:3b. The M5 receives questions and matched excerpts through SSH. If the M5 sleeps the Air falls back to excerpts. Shared Wi-Fi may block device-to-device traffic. Never expose Ollama to the network. To retire this setup stop the tunnel with Control-C and turn off Remote Login if unused.

## Prepare while the old bot runs

Install Python 3.11 or 3.12 and [Ollama](https://ollama.com/download/mac) if supported. In Ollama settings disable cloud features and keep network exposure off. Open Ollama. In Terminal use a fresh folder.

```sh
cd "$HOME"
git clone https://github.com/owariosu-droid/crumbindexreposit.git
cd crumbindexreposit
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python verify.py
python test_ollama.py
ollama pull llama3.2:3b
ollama run llama3.2:3b "Reply with ready"
```

The model download needs internet. If the Mac struggles use llama3.2:1b in both Ollama commands and set OLLAMA_MODEL=llama3.2:1b in the new .env. An empty OLLAMA_MODEL= disables summaries. Search works without Ollama.

## Switch once

Stop the old bot with Control-C or stop its service and disable auto-restart. Leave the old folder intact. Replace the example path below with your actual old folder. If DATABASE_PATH was customized, use that file as the backup source. Confirm the backup succeeded before starting.

```sh
cd "$HOME/crumbindexreposit"
OLD="/full/path/to/old/Crumbindex"
cp -i "$OLD/.env" .env && chmod 600 .env
test -f "$OLD/assistant_index.db" && test ! -e assistant_index.db && sqlite3 "$OLD/assistant_index.db" ".backup assistant_index.db"
sqlite3 -readonly assistant_index.db "SELECT COUNT(*) FROM messages;"
```

Check .env privately. Keep DISCORD_TOKEN and GUILD_IDS (or GUILD_ID), set DATABASE_PATH=assistant_index.db and remove any obsolete OpenAI key from this copy. Never commit private files. Start from the new folder.

```sh
.venv/bin/python bot.py
```

Keep the Mac awake and Terminal running. Wait for slash command sync. Try /assistant_status, /ask and /search. Check a second member's results with different permissions. If commands are absent check GUILD_IDS, applications.commands installation scope, Message Content Intent and channel permissions. When satisfied update your service to use this folder and its .venv/bin/python with bot.py. For rollback stop this copy first and restart the old one. Later updates require stopping, git pull --ff-only, reinstalling requirements in the venv and restarting.

## Privacy and limits

Local Ollama at 127.0.0.1:11434 receives only the question, topic and selected records. Keep this service local and trusted. No web search tools. Discord still requires internet. The bot serializes inference and falls back to excerpts after six seconds waiting for a busy model or a failed request. Model summaries can make mistakes. Check numbered sources. No model conversation is shared across users.

## Local keyword memory

An administrator can run /index_server history_limit:0 once for all available text channel history. Check skipped channels.

- /ask question:printer setup guide searches the server. Use follow_up:True to combine new keywords with the last topic. Try "back to printer" later.
- /ask question:my printer guide looks for your own messages with those keywords.
- /ask question:what was my previous schedule? looks for the second newest distinct matching post you authored. If there is only one match it is labeled as such. Ask "before that", "show all my schedules", then "more" to page through personal matches.
- /forget removes your ten most recent saved search topics and position in this server. These persist locally across channels and restarts until cleared or displaced. It leaves the server index intact. Replies are ephemeral. Keep the database private.

Matches are excerpts, not verified facts. Dates describe posting time. Schedule patterns can miss unusual formats or match unrelated times. Consecutive identical matches are collapsed. Only indexed text is used for personal timelines. File search uses metadata. The index does not preserve prior edits, and offline deletions may be stale. Check Jump links. Keyword matching is English-oriented. Run python3 verify.py for an offline synthetic test.
