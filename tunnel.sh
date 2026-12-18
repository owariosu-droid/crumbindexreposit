#!/bin/bash
# Run on the bot host. Forward only the loopback Ollama socket.
set -eu
target=${1:-}
if [[ ! "$target" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]; then
  echo "Usage: bash tunnel.sh username@hostname.local" >&2
  exit 2
fi
while true; do
  ssh -N -T -a -x -o ExitOnForwardFailure=yes -o ConnectTimeout=10 \
    -o ServerAliveInterval=15 -o ServerAliveCountMax=2 \
    -L 127.0.0.1:11434:127.0.0.1:11434 "$target" && exit 0
  echo "SSH disconnected. Retry in 30 seconds. Press Ctrl-C to stop." >&2
  sleep 30
done
