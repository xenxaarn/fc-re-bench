#!/usr/bin/env bash
# Run one challenge across one or all models, streaming the agent's actions.
#   ./run_matrix.sh              # qwen17, tier1, structured tools
#   ./run_matrix.sh all          # all three models
#   ./run_matrix.sh all t3_hash raw-bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

WHICH="${1:-qwen17}"
CHALLENGE="${2:-t1_plaintext}"
MODE="${3:-tools}"
PORT="${PORT:-8080}"
STEPS="${STEPS:-25}"
REPEATS="${REPEATS:-1}"
VERBOSE="${VERBOSE:-1}"
THINKING="${THINKING:-0}"
PROMPT_VARIANT="${PROMPT_VARIANT:-neutral}"
VFLAG=()
[ "$VERBOSE" = "1" ] && VFLAG=(--verbose)
TFLAG=()
[ "$THINKING" = "1" ] && TFLAG=(--thinking)
PFLAG=(--prompt-variant "$PROMPT_VARIANT")

if [ "$WHICH" = "all" ]; then
  MODELS=(qwen17 phi4 qwen35)
else
  MODELS=("$WHICH")
fi

./bench-session.sh || true

for m in "${MODELS[@]}"; do
  echo
  echo "############################################################"
  echo "# model=$m  challenge=$CHALLENGE  mode=$MODE  steps=$STEPS  repeats=$REPEATS  thinking=$THINKING  prompt_variant=$PROMPT_VARIANT"
  echo "############################################################"
  ./run_llm.sh "$m" "$PORT" >"logs/llama-$m.log" 2>&1 &
  SRV=$!
  for _ in $(seq 1 240); do
    if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then break; fi
    if ! kill -0 "$SRV" 2>/dev/null; then
      echo "server died for $m; see logs/llama-$m.log"; tail -20 "logs/llama-$m.log"; exit 1
    fi
    sleep 1
  done
  for r in $(seq 1 "$REPEATS"); do
    echo
    echo "--- $m repeat $r/$REPEATS ---"
    python3 -m harness.run_bench \
      --model "$m" --challenge "$CHALLENGE" --mode "$MODE" \
      --max-steps "$STEPS" --server "http://127.0.0.1:$PORT" "${VFLAG[@]}" "${TFLAG[@]}" "${PFLAG[@]}" || true
  done
  kill "$SRV" 2>/dev/null || true
  wait "$SRV" 2>/dev/null || true
  sleep 2
done

echo
echo "results:"
tail -n 12 logs/runs.csv
