#!/usr/bin/env bash
# End-to-end Tier-1 smoke test: one structured run and one raw-bash run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

MODEL="${1:-qwen17}"
PORT="${2:-8080}"
STEPS="${3:-12}"

echo "== session check =="
./bench-session.sh

echo "== starting llama-server ($MODEL) =="
./run_llm.sh "$MODEL" "$PORT" >"logs/smoke-llama.log" 2>&1 &
SRV=$!
trap 'kill $SRV 2>/dev/null || true' EXIT
for i in $(seq 1 180); do
  if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then break; fi
  if ! kill -0 "$SRV" 2>/dev/null; then echo "server died; see logs/smoke-llama.log"; exit 1; fi
  sleep 1
done
curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null || { echo "server not healthy"; exit 1; }
echo "server healthy"

echo "== structured tools =="
python3 -m harness.run_bench --model "$MODEL" --challenge t1_plaintext \
  --mode tools --max-steps "$STEPS" --server "http://127.0.0.1:$PORT" --keep-vm

echo "== raw bash =="
python3 -m harness.run_bench --model "$MODEL" --challenge t1_plaintext \
  --mode raw-bash --max-steps "$STEPS" --server "http://127.0.0.1:$PORT" --keep-vm

echo "== summary =="
tail -n 3 logs/runs.csv
