#!/bin/bash
# Existing loopback tunnel by default. --private requires a verified M5 host key.
set -eu
target=${1:-}
mode=${2:-}
if [[ ! "$target" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*$ || ( -n "$mode" && "$mode" != --private ) ]]; then
  echo "Usage: bash tunnel.sh username@hostname.local [--private]" >&2
  exit 2
fi
forward=127.0.0.1:11434:127.0.0.1:11434
options=(-o StrictHostKeyChecking=ask)
if [[ "$mode" == --private ]]; then
  umask 077
  dir="$HOME/.local/state/crumbindex"
  mkdir -p "$dir"
  [[ -O "$dir" && ! -L "$dir" ]] || exit 1
  chmod 700 "$dir"
  exec 9>"$dir/tunnel.lock"
  flock -n 9 || { echo 'Private tunnel already running.' >&2; exit 1; }
  forward="$dir/ollama.sock:127.0.0.1:11434"
  options=(-F /dev/null -o StrictHostKeyChecking=yes -o HostKeyAlgorithms=ssh-ed25519
    -o StreamLocalBindUnlink=yes -o StreamLocalBindMask=0177 -o UpdateHostKeys=no)
  if [[ -f "$HOME/.ssh/crumbindex_m5" ]]; then
    options+=(-o IdentitiesOnly=yes -o PreferredAuthentications=publickey -i "$HOME/.ssh/crumbindex_m5")
  fi
fi
while true; do
  ssh "${options[@]}" -N -T -a -x -o ExitOnForwardFailure=yes -o ConnectTimeout=10 \
    -o ServerAliveInterval=15 -o ServerAliveCountMax=2 \
    -L "$forward" "$target" && exit 0
  echo "SSH disconnected. Retry in 30 seconds. Press Ctrl-C to stop." >&2
  sleep 30
done
