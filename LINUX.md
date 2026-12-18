# CrumbIndex on Linux Mint

## Upgrade the existing service

Run these on the Air from the existing checkout. Keep the current .env and SQLite database private. Back them up before deployment. The code update requires no new Python dependencies, database reset or Discord invite.

```bash
cd ~/services/crumbindex
git status --short
git pull --ff-only
.venv/bin/python -m unittest -v && .venv/bin/python verify.py && .venv/bin/python test_ollama.py
```

After the tests pass, run the following.

```bash
sudo systemctl restart crumbindex
systemctl status crumbindex --no-pager
```

The bot resyncs commands on startup. Check /assistant_status, then ask a general question, a question about a known workplace post, and a follow-up. Verify links using a member with limited access. Set CRUMB_WORK_TERMS in the Air's .env to a comma-separated list of local names and abbreviations you want to trigger retrieval. Restart after configuration changes. Terms apply to all configured servers, while searches and memory remain scoped to the current server.

## Two private choices

Run /ask with a question. Only the requester can choose a button in the original server and channel. The prompt expires after 90 seconds. No lookup happens until selection.

- **AI + archive** uses conversation history and checks relevant server posts when appropriate. Source links support archive claims. Any additional model advice appears separately. A general question can bypass the archive.
- **Archive only** uses SQLite, keyword ranking, synonyms and personal timelines. It skips Ollama, embeddings and AI planning. Its questions and topics are saved locally in a separate history. The reply still travels through Discord. /forget clears both histories for you on that server.

To skip the buttons, use mode:auto or mode:archive. Existing mode:general and mode:server remain available. The latter still calls AI to summarize evidence. /search stays a direct local lookup.

## Private M5 tunnel

The existing SSH loopback tunnel remains supported. SSH encrypts and authenticates traffic in both directions. Verify the M5 host key and limit Remote Login to the intended account. Keep Ollama network exposure and cloud models disabled. Never share the bot token or private SSH keys. Trust both computers and their local administrators. Loopback TCP is reachable by other local processes.

For stronger isolation on Linux, use the optional private socket below. This removes the need for a local TCP listener for the M5. The Linux fallback remains on 127.0.0.1:11435. These instructions assume a standard SSH port and a resolvable M5 hostname.

1. On the M5 run these commands and record the user, host and ED25519 fingerprint.

```bash
echo "$(whoami)@$(scutil --get LocalHostName).local"
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

2. On Linux replace the example target. Compare the fingerprint against the one you read directly on the M5 before accepting. Stop if it differs. If the key is already known, check it with ssh-keygen. This one-time login uses your usual SSH authentication.

```bash
TARGET='username@hostname.local'
ssh -F /dev/null -o StrictHostKeyChecking=ask -o HostKeyAlgorithms=ssh-ed25519 "$TARGET" true
ssh-keygen -F "${TARGET#*@}" -l
```

3. From the Linux checkout start the new tunnel in its own terminal. It requires a previously trusted host key. Keep it running.

```bash
bash tunnel.sh "$TARGET" --private
```

4. From another Linux terminal verify the connection, then set CRUMB_PRIVATE_TUNNEL=1 in the bot's .env and restart crumbindex. Stop the old TCP tunnel only after /assistant_status and an AI question work on the M5 model.

```bash
curl --unix-socket "$HOME/.local/state/crumbindex/ollama.sock" -fsS http://localhost/api/tags
```

The bot checks socket ownership and permissions. A missing or unsafe socket disables the M5 path. It will not retry on the former TCP port. To roll back, restore the original tunnel and remove CRUMB_PRIVATE_TUNNEL before restarting. Password authentication may prompt again after disconnects.

For key authentication use a dedicated ED25519 key at ~/.ssh/crumbindex_m5 on Linux. Keep its private half on Linux. The private tunnel script automatically selects this key when present. On the M5, a dedicated public key entry in ~/.ssh/authorized_keys can restrict its use to this forward. Prefix that one public key with the following options and a space. Leave other keys unchanged.

```text
restrict,port-forwarding,permitopen="127.0.0.1:11434",command="/usr/bin/false"
```

For a dedicated SSH account, an administrator can also restrict AllowTcpForwarding to local and PermitOpen to 127.0.0.1:11434 in sshd configuration. No SSH changes are required to keep using the existing tunnel.

## Optional CPU answers while the M5 sleeps

The default works without extra installs. When both models are offline the Air can answer greetings and show short linked matches using local terms and synonyms. New AI-generated answers require a running model. To add a small secondary model, keep the M5 tunnel on 11434. The separate Linux service uses only 127.0.0.1:11435. The 4 GB Air may be slow. Memory pressure, thermal throttling, or timeouts can still cause excerpt-only answers.

The installer targets x86-64 Linux with systemd. Allow several GB for the archive and extraction. Inspect the script and unit before running. It downloads the official Ollama Linux archive from GitHub, verifies the release SHA-256, installs under /opt/crumb-ollama, enables a dedicated service and pulls qwen2.5:0.5b. It leaves the normal Ollama port and your bot configuration alone. Run as your regular user. The script invokes sudo for system changes.

```bash
cd ~/services/crumbindex
sudo apt install curl zstd
bash install-fallback.sh
```

Test the backup directly, even while the M5 is connected.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:11435/api/generate -d '{"model":"qwen2.5:0.5b","prompt":"Reply with ready","stream":false,"options":{"num_ctx":2048,"num_predict":20}}'
```

Edit .env using nano and add or update one line.

```ini
OLLAMA_FALLBACK_MODEL=qwen2.5:0.5b
```

Restart crumbindex. With the M5 asleep, check /assistant_status for Linux fallback and try /ask mode:general. The bot checks the primary again on subsequent requests. A small model can make mistakes, especially with citations. Verify the original posts. If the download alone failed, retry with the command below.

```bash
OLLAMA_HOST=127.0.0.1:11435 /opt/crumb-ollama/bin/ollama pull qwen2.5:0.5b
```

For diagnostics use `sudo journalctl -u crumb-ollama -n 30 --no-pager`. To disable, remove OLLAMA_FALLBACK_MODEL from .env, restart crumbindex, then run `sudo systemctl disable --now crumb-ollama`.

## Optional semantic retrieval

On the M5 run `ollama pull nomic-embed-text`. Keep the SSH tunnel open. On the Air set the following in .env and restart crumbindex.

```ini
OLLAMA_EMBED_MODEL=nomic-embed-text:latest
```

This opts in to sending eligible indexed message text to the local embedding model on the M5 via the tunnel. Use only a trusted host. The cache contains vectors, message IDs, model names and hashes in the local crumb_vectors table. Treat it as private. For an initial backfill, run the following on the Air during quiet hours.

```bash
cd ~/services/crumbindex
.venv/bin/python vectors.py
```

Backfill processes configured guilds, including private indexed channels. It can be interrupted and resumed. Retrieval checks current permissions and content hashes. Removed or edited posts cannot match their stale vectors. Unused cache entries may remain on disk. Subsequent archive queries can refresh up to 16 eligible messages per server every five minutes in the background. Embeddings cover message text only, up to 1,600 characters per post. If the M5 is offline or the embed model is missing, keyword and synonym matching continue. Remove OLLAMA_EMBED_MODEL and restart to disable.

## Safety and limits

Likely secrets, credential channels and common injection patterns are filtered. This is best effort. Restrict bot access to sensitive channels in Discord, rotate exposed credentials and never commit .env or database backups. Existing archived text is unchanged. Old messages deleted while the bot was offline can remain in the index. Guidance is model knowledge. Linked posts support archive claims, but a quote match cannot prove interpretation or policy authority.

## Privacy and resource settings

[Copy this short member guide into Discord](SERVER-GUIDE.md). Apply the update first.

Keep the bot out of channels that store credentials. In Discord deny the bot View Channel there and avoid giving it Administrator. For an additional filter, enable Developer Mode in Discord settings, right-click each channel and copy its ID. In the Linux checkout edit .env and restart crumbindex. Example IDs below are placeholders. Enter comma-separated numeric IDs without quotes. Omit unused settings.

```ini
CRUMB_EXCLUDE_CHANNELS=111111111111111111,222222222222222222
CRUMB_PRIVATE_CHANNELS=333333333333333333
```

- Excluded channels are skipped for new indexing, archive answers, direct searches and embedding generation. Exclusion wins if listed in both places. Use the text channel ID, not a category ID.
- Private channel posts stay in SQLite. The bot uses short spoiler previews instead of passing those records to the model. In a private channel a question uses local lookup only. In a normal channel the AI planner may see your question before a private source matches. Use Archive only if you want to avoid model calls for the question.
- Detected personal details, schedules and text marked confidential or with Discord spoilers receive similar display protection. Credential-like content is filtered more strictly and can cause an entire post and its attachment metadata to be skipped. Recognition is heuristic. Spoilers can be opened, copied or shown in notifications. They do not encrypt data or replace Discord permissions.
- Updating does not scrub old databases, backups, vectors or conversation history. Protect the host, rotate exposed credentials and review backups separately. Use /forget to clear your saved conversations. Stop the service before making a complete backup. Keep the directory private and never commit .env, SQLite files or backup copies.
- On the Air, use Archive only or /search for the least AI work. Embeddings and the Linux fallback remain opt-in. Automatic embedding refresh now schedules at most one batch of 16 per active guild per five minutes per process. Explicit vectors.py backfill still runs through the full eligible archive. Avoid running full backfill and /index_server together. Search reuses permissions only within a single request, then rechecks access before delivery.
- To check the update safely, post a fictional example like “Confidential: test printer moved to Room Blue” in an authorized test channel. Search for “Room Blue” and verify the spoiler. Test with a second user who cannot read the channel. They should receive no result from that post. Never use a real credential to test.
