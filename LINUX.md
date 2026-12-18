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

Backfill processes configured guilds, including private indexed channels. It can be interrupted and resumed. Retrieval checks current permissions and content hashes. Removed or edited posts cannot match their stale vectors. Unused cache entries may remain on disk. Subsequent archive queries can refresh up to 32 eligible messages in the background. Embeddings cover message text only, up to 1,600 characters per post. If the M5 is offline or the embed model is missing, keyword and synonym matching continue. Remove OLLAMA_EMBED_MODEL and restart to disable.

## Safety and limits

Likely secrets, credential channels and common injection patterns are filtered. This is best effort. Restrict bot access to sensitive channels in Discord, rotate exposed credentials and never commit .env or database backups. Existing archived text is unchanged. Old messages deleted while the bot was offline can remain in the index. Guidance is model knowledge. Linked posts support archive claims, but a quote match cannot prove interpretation or policy authority.
