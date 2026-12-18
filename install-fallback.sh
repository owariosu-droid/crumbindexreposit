#!/usr/bin/env bash
# Linux x86-64 only. Does not install the default Ollama daemon on the SSH port.
set -euo pipefail
cd "$(dirname "$0")"
[[ $(uname -sm) == "Linux x86_64" ]] || { echo 'Requires x86-64 Linux'; exit 1; }
for tool in curl tar zstd systemctl ss python3; do
  command -v "$tool" >/dev/null || { echo "Missing $tool"; exit 1; }
done
if [[ -n "$(ss -H -ltn 'sport = :11435')" ]] || [[ -e /etc/systemd/system/crumb-ollama.service || -e /opt/crumb-ollama ]]; then
  echo "Port 11435 or the fallback service is already installed. See the guide."
  exit 1
fi
tempdir=$(mktemp -d)
trap 'rm -rf "$tempdir"' EXIT
echo 'Fetching official Linux Ollama release information...'
curl -fsSL --retry 2 https://api.github.com/repos/ollama/ollama/releases/latest -o "$tempdir/release.json"
python3 - "$tempdir" <<'PY'
import json, sys, pathlib, re
tmp=pathlib.Path(sys.argv[1])
release=json.loads((tmp/'release.json').read_text())
asset=next(a for a in release['assets'] if a['name']=='ollama-linux-amd64.tar.zst')
url=asset['browser_download_url']
digest=asset.get('digest','')
if not re.fullmatch(r'https://github.com/ollama/ollama/releases/download/v[\w.-]+/ollama-linux-amd64.tar.zst',url) or not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):
    raise SystemExit('No verified download available')
(tmp/'url').write_text(url)
(tmp/'checksum').write_text(digest[7:]+'  archive.tar.zst\n')
print('Download size in MB:',asset['size']//1000000)
PY
curl --proto '=https' --proto-redir '=https' -fL --retry 2 "$(cat "$tempdir/url")" -o "$tempdir/archive.tar.zst"
(cd "$tempdir" && sha256sum -c checksum)
sudo install -d -m 755 /opt/crumb-ollama
sudo tar --zstd --no-same-owner -xf "$tempdir/archive.tar.zst" -C /opt/crumb-ollama
sudo install -m 644 crumb-ollama.service /etc/systemd/system/crumb-ollama.service
sudo systemd-analyze verify /etc/systemd/system/crumb-ollama.service
sudo systemctl daemon-reload
sudo systemctl enable --now crumb-ollama
export OLLAMA_HOST=127.0.0.1:11435
curl --noproxy '*' --retry 10 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:11435/api/tags >/dev/null
/opt/crumb-ollama/bin/ollama pull qwen2.5:0.5b
echo 'Set OLLAMA_FALLBACK_MODEL=qwen2.5:0.5b in .env and restart CrumbIndex.'
