#!/usr/bin/env bash
# Launch llama.cpp server for one benchmark model.
#   ./run_llm.sh [qwen17|phi4|qwen35|qwen35_ollama|<path.gguf>] [port]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
ALIAS="${1:-qwen17}"
PORT="${2:-8080}"

case "$ALIAS" in
  qwen17) MODEL="$ROOT/models/mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf" ;;
  phi4)   MODEL="$ROOT/models/Phi-4-mini-instruct-abliterated.Q4_K_M.gguf" ;;
  qwen35) MODEL="$ROOT/models/Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf" ;;
  *)
    if [ -f "$ALIAS" ]; then MODEL="$ALIAS"; else
      echo "unknown model alias: $ALIAS" >&2
      exit 1
    fi
    ;;
esac

[ -f "$MODEL" ] || { echo "missing model: $MODEL" >&2; exit 1; }

LLAMA_SERVER="${LLAMA_SERVER:-$ROOT/vendor/llama.cpp/build/bin/llama-server}"
if [ ! -x "$LLAMA_SERVER" ]; then
  echo "llama-server not found. Run ./scripts/build_llama.sh or set LLAMA_SERVER." >&2
  exit 1
fi

echo "model: $MODEL"
echo "port:  $PORT  ctx: 8192  threads: 4  kv: q8_0/q8_0  fa: on"

exec "$LLAMA_SERVER" \
  -m "$MODEL" \
  --ctx-size 8192 \
  --threads 4 \
  --cache-type-k q8_0 \
  --cache-type-v q8_0 \
  --flash-attn on \
  --jinja \
  --parallel 1 \
  --batch-size 256 \
  --ubatch-size 128 \
  --host 127.0.0.1 \
  --port "$PORT" \
  --no-webui
