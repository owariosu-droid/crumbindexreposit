# CrumbIndex

[Copy the Discord member guide](SERVER-GUIDE.md) · [Privacy and performance settings](LINUX.md#privacy-and-resource-settings)

[Linux deployment, optional CPU fallback and embedding setup](LINUX.md)

With no mode specified, /ask presents two private buttons. **AI + archive** uses auto mode. **Archive only** stays in SQLite with isolated history and no model calls. See the Linux guide for private SSH socket setup.

**Auto mode** can combine linked server claims and separately labeled general guidance. It uses local routing rules and an Ollama planning request for ambiguous workplace questions. Ranking considers whole words, phrases, term rarity, related vocabulary and optional local embeddings. Up to two messages within four minutes of each of the top three hits in the same channel can provide discussion context. The source limit still applies. Model hints cannot change access checks. Personal timelines retain author and date constraints.

**Search** shows three compact previews by default. Use the results option for up to ten. It runs without a model and filters likely credentials.

## Conversational commands

- **/ask mode:auto** automatically chooses a greeting, general Ollama conversation or a server lookup. Try “How does SSH forwarding work?” followed by “Can you show a Linux example?” General answers use model knowledge and recent conversation, without searching the server.
- For archive questions try “What did we decide about backups?” or “What was my previous schedule?” followed by “before that?” and “show all my schedules”. Use **mode:server** to require evidence or **mode:general** for general knowledge. **follow_up:True** continues the prior topic. “Back to printer” recalls a saved archive topic. Automatic routing and keyword matches use English heuristics.
- **/search** keeps its existing filters and returns direct indexed results without calling Ollama. **/assistant_status** checks availability. **/forget** clears your saved conversation and topics for this server while keeping the message index.
- Answers are ephemeral. Each server/member pair has up to ten recent successful turns and ten archive topics in the existing local crumb_context table. This spans channels and restarts. Questions and general replies are stored in bounded form. Avoid entering secrets. Archive answers are retrieved again under current permissions. Server text is never copied into conversation history.
- General answers are labeled separately. Archive answers cite only selected posts. The bot checks quoted evidence against records and constructs jump links. A matching quote cannot prove that a summary interprets it correctly. Verify important claims against the posts. Injection filters and instruction separation reduce risk but cannot guarantee model reliability. The model has no tools.
- Schedule matching uses posting order and English patterns. A previous matching post may describe a proposed shift. Files are indexed by metadata only. Deleted messages missed while offline may remain in the index.

## Updating an existing Linux Mint installation

In the existing clone, with your service account, check the working tree and update the code.

```sh
git status --short
git pull --ff-only
.venv/bin/python -m unittest -v
.venv/bin/python verify.py
.venv/bin/python test_ollama.py
```

Keep your .env, database, working directory and M5 tunnel unchanged. No additional packages, data migration or reindex are required for this update. Tests use temporary SQLite data and a simulated model. Restart your existing process once after tests pass. If installed as crumbindex.service, use `sudo systemctl restart crumbindex` and `systemctl status crumbindex --no-pager`. Otherwise restart with your usual process manager. Startup resyncs slash commands. Verify /assistant_status and try both modes with a restricted member. Use an administrator's /index_server history_limit:0 only if you need to backfill missing history.

## Original macOS setup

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

## Ollama and privacy

The bot uses only the existing loopback Ollama endpoint, including over the SSH tunnel. Disable Ollama cloud features and use a local model with JSON schema support. General requests include recent general turns. Server requests include the current question, topic, selected accessible records and bounded follow-up context. Optional embeddings and Linux failover are described in the Linux guide. The model never browses the web. Discord connectivity remains required. If Ollama is busy or unreachable, general questions get an availability notice and archive requests can return short attributed excerpts. Invalid model evidence is withheld.
