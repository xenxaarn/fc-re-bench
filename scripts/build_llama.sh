#!/usr/bin/env bash
# Build llama.cpp with native AVX2/FMA tuning on this host.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/vendor/llama.cpp"
JOBS="${JOBS:-4}"

command -v cmake >/dev/null || { echo "cmake is required" >&2; exit 1; }
command -v git >/dev/null || { echo "git is required" >&2; exit 1; }

if [ ! -d "$SRC/.git" ]; then
  mkdir -p "$ROOT/vendor"
  git clone --depth 1 https://github.com/ggml-org/llama.cpp "$SRC"
fi

cmake -S "$SRC" -B "$SRC/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_NATIVE=ON \
  -DGGML_AVX2=ON \
  -DGGML_FMA=ON \
  -DLLAMA_CURL=OFF \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_EXAMPLES=OFF

cmake --build "$SRC/build" -j"$JOBS" --target llama-server llama-cli

"$SRC/build/bin/llama-server" --version | head -1
echo "built: $SRC/build/bin/llama-server"
