#!/usr/bin/env bash
# Resilient single-stream model fetcher (hf-mirror, resume, sha256 verify).
# qwen17 first so a smoke test is possible quickly, then Phi + 4B in parallel.
set -u
cd "$(dirname "$0")/../models" || exit 1
MIRROR="https://hf-mirror.com"
DIRECT="https://huggingface.co"

fetch() {
  local path="$1" file="$2" want="$3" sha="$4"
  local url="$MIRROR/$path" tries=0
  while :; do
    local have=0
    [ -f "$file" ] && have=$(stat -c%s "$file" 2>/dev/null || echo 0)
    if [ "$have" -eq "$want" ]; then break; fi
    tries=$((tries+1))
    if [ "$tries" -gt 120 ]; then echo "FAIL $file ($have/$want)"; return 1; fi
    echo "GET $file ($have/$want) try $tries"
    if ! curl -fL --http1.1 --retry 8 --retry-delay 4 --retry-all-errors \
         --connect-timeout 30 -C - -o "$file" "$url"; then
      # fall back to the direct endpoint if the mirror dies
      curl -fL --http1.1 --retry 4 --retry-delay 4 --retry-all-errors \
           --connect-timeout 30 -C - -o "$file" "$DIRECT/$path" || true
    fi
    sleep 2
  done
  if [ -n "$sha" ]; then
    echo "$sha  $file" | sha256sum -c - || return 1
  fi
  echo "OK $file"
}

fetch "bartowski/mlabonne_Qwen3-1.7B-abliterated-GGUF/resolve/main/mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf" \
  mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf 1107408832 \
  bea197fd05bad4126cdfe3198b53e6458b731ba554d9bc33548d0259788a7ba8 || exit 1

fetch "mradermacher/Phi-4-mini-instruct-abliterated-GGUF/resolve/main/Phi-4-mini-instruct-abliterated.Q4_K_M.gguf" \
  Phi-4-mini-instruct-abliterated.Q4_K_M.gguf 2491875424 \
  e3b3983f0a84d2966ad6563578affaa89b6ba2543dfa77a99987cbd913906108 &
P1=$!
fetch "mradermacher/Huihui-Qwen3.5-4B-abliterated-GGUF/resolve/main/Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf" \
  Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf 2707514688 \
  423f10b6ec2d99c3378143d7cd3b80eb4887b3ed92103103ac59173b404f4f7c &
P2=$!
wait $P1 $P2
echo "ALL MODELS DONE"
