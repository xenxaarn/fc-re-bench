#!/usr/bin/env bash
# Prepare the host for a benchmark run: unload Ollama models, report RAM, warn on browsers.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "== unloading Ollama models (if any) =="
if command -v ollama >/dev/null 2>&1; then
  ollama ps 2>/dev/null | tail -n +2 | awk 'NF {print $1}' | while read -r m; do
    [ -n "$m" ] && ollama stop "$m" 2>/dev/null && echo "stopped $m"
  done
else
  echo "ollama not installed"
fi

echo
free -h
AVAIL_MIB=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
echo "MemAvailable: ${AVAIL_MIB} MiB"

BROWSERS=""
for b in firefox chrome chromium google-chrome brave; do
  pgrep -x "$b" >/dev/null 2>&1 && BROWSERS="$BROWSERS $b"
done
if [ -n "$BROWSERS" ]; then
  echo
  echo "WARNING: browser(s) running:$BROWSERS (~2-3 GiB)."
  echo "         1.7B needs ~3.1 GiB free; Phi/4B needs ~4.7 GiB free."
  echo "         Close them, or run: systemctl isolate multi-user.target"
fi

echo
if [ "$AVAIL_MIB" -lt 4700 ]; then
  echo "Result: 4B/Phi runs are NOT safe right now."
  echo "        1.7B runs need >= 3200 MiB."
else
  echo "Result: ok for any model (>= 4700 MiB free)."
fi
