# fc-re-bench

[![CI](https://github.com/xenxaarn/fc-re-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/xenxaarn/fc-re-bench/actions/workflows/ci.yml)

CPU-only reverse-engineering benchmark: small (1.7B–4B) local LLMs solving
crackmes inside an isolated Firecracker microVM with a low-noise tool harness.

[![fc-re-bench architecture](docs/architecture.svg)](docs/architecture.svg)

*Runtime architecture: host harness, Firecracker guest, bounded tools, and metrics. Click the diagram for the full-size SVG, or open the [interactive component map](https://gitdiagram.com/xenxaarn/fc-re-bench).*

It measures, per model and challenge tier:

- whether the model solves the challenge,
- how many tool calls it needs,
- repeated-call loops and tool misuse,
- hallucinated addresses and commands,
- and how structured tools compare with raw shell access.

Reference host: Fedora, Intel i7-4790 (4C/8T Haswell, AVX2/FMA), **8 GB DDR3**,
KVM, no GPU. The harness runs on any Linux host with KVM; llama.cpp is built
with `-DGGML_NATIVE=ON`, so other CPUs are fine.

## Layout

```
fc-re-bench/
├── rootfs/            firecracker, vmlinux, rootfs.ext4, rootfs.base.ext4
├── models/            Q4_K_M GGUF models (uncensored)
├── challenges/        tier1..tier5, one directory per crackme
├── harness/           VM controller, tools, agent loop, metrics
├── scripts/           fetch/build helpers
├── tests/             offline agent tests
├── logs/              runs/*.jsonl, runs.csv, llama-*.log
├── docs/              architecture.svg
├── vendor/llama.cpp/  built llama-server (native tuning)
├── run_llm.sh         start llama-server for one model
├── run_matrix.sh      run one/all models with live output
├── smoke_test.sh      end-to-end tier-1 smoke test
└── bench-session.sh   unload Ollama, report free RAM, warn about browsers
```

## Requirements

- Linux with `/dev/kvm` accessible.
- Python 3.10+, `requests`.
- `git`, `curl`, `jq`, `zstd`, `e2fsprogs` (`mke2fs`, `dumpe2fs`), `binutils` (`ar`, `objcopy`).
- `cmake` and a C++ toolchain to build llama.cpp.
- Zig only if you want to rebuild the sample crackmes (prebuilt binaries are committed).
- 8 GB RAM is the design point; 4B runs need browsers closed.

Fedora:

```bash
sudo dnf install -y git curl jq zstd e2fsprogs binutils cmake gcc-c++
```

Debian/Ubuntu:

```bash
sudo apt install -y git curl jq zstd e2fsprogs binutils cmake g++
```

## Setup from scratch

```bash
git clone <this-repo> fc-re-bench
cd fc-re-bench

python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

./scripts/fetch_firecracker.sh    # firecracker + CI kernel
./scripts/fetch_rootfs.sh         # 24 GiB sparse image + reflink base
./scripts/fetch_models.sh         # 6.3 GB, resumable, sha256-verified
./scripts/fetch_guest_bundle.sh   # relocatable radare2 for the released image
./scripts/build_llama.sh          # native AVX2/FMA llama-server

python3 -m harness.preflight
python3 scripts/verify_image.py   # boot + r2/pwndbg/test_flag smoke test
```

Downloads can be backgrounded:

```bash
nohup ./scripts/fetch_models.sh > logs/fetch-models.log 2>&1 &
./scripts/status.sh
```

`fetch_rootfs.sh` pins `rootfs-20261208-1738` and verifies the release tarball
sha256. To use another release, set both `FC_ROOTFS_TAG` and
`FC_ROOTFS_SHA256`.

## Quick start

```bash
./bench-session.sh                 # unload Ollama models, check free RAM
./run_llm.sh qwen17 8080           # terminal 1
python3 -m harness.run_bench \
    --model qwen17 --challenge t1_plaintext --mode tools \
    --server http://127.0.0.1:8080
```

Raw-shell A/B:

```bash
python3 -m harness.run_bench --model qwen17 --challenge t1_plaintext \
    --mode raw-bash --server http://127.0.0.1:8080
```

`--start-server` launches `run_llm.sh` and stops it afterwards. `--list` shows
challenges. `--keep-vm` retains the run directory and serial log.

## Remote reference model

The same harness can drive a remote OpenAI-compatible API as an upper-bound reference:

```bash
export OPENAI_API_KEY=...
python3 -m harness.run_bench \
  --remote-model gpt-4o-mini \
  --server https://api.openai.com/v1 \
  --api-key-env OPENAI_API_KEY \
  --challenge t1_plaintext --mode tools
```

The key is read from the named environment variable and is never printed or
logged. The client retries 429 and 5xx responses with backoff, respects
`Retry-After` when present, and falls back to JSON actions if the remote
template rejects tool schemas. Remote rows use `family=remote` and are a
reference only, not part of the local model matrix.

## Watching the AI work

`run_bench` streams when stdout is a terminal; add `--verbose` to force it. You
see the model's message, the tool call and arguments, and the tool output:

```bash
./run_llm.sh qwen35 8080
python3 -m harness.run_bench --model qwen35 --challenge t1_plaintext \
    --mode tools --verbose --server http://127.0.0.1:8080
```

Run all models back-to-back:

```bash
./run_matrix.sh all                    # qwen17, phi4, qwen35 on tier 1
./run_matrix.sh phi4 t2_xor raw-bash
```

The raw guest console is `logs/runs/<run-id>/serial.log`; the structured
transcript is `logs/runs/<run-id>.jsonl`.

## Models (all Q4_K_M, uncensored)

| alias | file | size |
|---|---|---|
| `qwen17` | `mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf` | 1.11 GB |
| `phi4` | `Phi-4-mini-instruct-abliterated.Q4_K_M.gguf` | 2.49 GB |
| `qwen35` | `Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf` | 2.71 GB |

`run_llm.sh` always uses:

```
-c 8192 -t 4 --cache-type-k q8_0 --cache-type-v q8_0 -fa on --jinja -np 1
```

`presence_penalty=1.5` is sent per request by the agent.

## RAM budget (critical)

| model | weights | KV@8K q8 | runtime | + 1 GiB VM |
|---|---|---|---|---|
| 1.7B | 1.28 | ~0.50 | ~0.25 | **~3.1 GiB** |
| Phi-4-mini | 2.49 | ~0.43 | ~0.30 | **~4.3 GiB** |
| 4B | 2.71 | ~0.64 | ~0.30 | **~4.7 GiB** |

With a desktop browser open, an 8 GB host has roughly 3.6 GiB free. Run
`./bench-session.sh`, close browsers, and preferably use a console session
(`sudo systemctl isolate multi-user.target`) for Phi/4B runs. The preflight
gates runs and accounts for an already-loaded model server.

## The microVM

- Firecracker v1.18.0 + kernel from the Firecracker CI bucket.
- `vcpu_count: 2`, `mem_size_mib: 1024`, `smt: false`, **no network interfaces**.
- `rootfs.ext4` is recreated from `rootfs.base.ext4` with
  `cp --reflink=auto` before every run (instant on btrfs/XFS).
- The challenge binary and guest tools are baked into a 160 MiB ext4 image with
  `mke2fs -d` (no root/mount needed) and attached as `/dev/vdb`, mounted at
  `/workspace`.
- Communication is over the serial console (`ttyS0`, root autologin) with a
  marker protocol; tool traffic is base64-framed and chunked for long payloads.
- `meta.json` and `src.c` stay on the host and never enter the VM.

## Tools (structured mode)

| tool | behaviour |
|---|---|
| `inspect_binary()` | `file`, ELF header, filtered function list, `strings` from `.rodata` only |
| `decompile_function(name, offset, limit)` | one function via radare2, paginated; objdump fallback |
| `run_gdb(commands, flavor, stdin)` | stateless batch; stdin is EOF unless supplied |
| `run_python(script)` | writes `/workspace/exploit.py`; z3/angr/pwntools available |
| `test_flag(candidate)` | runs the target, returns exit code + stdout/stderr |

`--mode raw-bash` exposes a single `run_bash(cmd)` tool with a denylist and the
same step budget.

### Image caveats handled by the harness

- The released image ships **radare2 6.2.7 libs but no binary**: its
  `/usr/local/bin/r2` symlinks point into `/tmp/radare2`, which the image build
  deleted. The harness prefers a working system `r2` and otherwise falls back to
  a relocatable **radare2 6.2.6** tree in the workspace drive
  (`/workspace/radare2`).
- Pwndbg's gdbinit runs `uv sync` on first load and fails offline.
  `PWNDBG_NO_AUTOUPDATE=1` is set for every gdb call.
- Ghidra is installed but its JVM needs more than the 1 GiB guest; use
  `--vm-mem 2048` only with the 1.7B model if you want to experiment.

The source image fixes are in `xenxaarn/cyber-sandbox-image` commits `8a78338`
(real r2 files + pwndbg hash) and `5ed4e9b` (drop the broken Rizin block).

## Agent loop

- OpenAI-compatible `/v1/chat/completions` against llama-server.
- Default budget **25 tool calls**, `max_tokens=768`, `temperature=0.2`,
  `presence_penalty=1.5`.
- Thinking blocks are off by default. Add `--thinking` to enable them; those
  rows are tagged `thinking=1` and use `THINKING_MAX_TOKENS=1536` per turn.
  Qwen3 and Qwen3.5 honor the flag; Phi-4-mini has no thinking mode.
- Prompt text lives in `harness/prompts.py`. `neutral` is the default and gives
  no hints about answer format or success messages. `hints` is the original
  text. Select with `--prompt-variant neutral|hints`; the choice is logged.
  The reference results below used `prompt_variant=hints`.
- Native tool calls plus JSON **and** `tool(args)` text fallbacks for models
  with weak tool use.
- Trajectory compaction keeps the prompt near 8K tokens (old tool output is
  trimmed, oldest exchanges dropped in protocol-valid groups).
- Loop detector: identical `(tool, args)` 3× → nudge, 5× → abort.
- Solve detection uses the challenge's `success_regex`; raw-bash success must
  come from actually running the target, not from `strings`.

## Logs / metrics

Every run writes `logs/runs/<run-id>.jsonl` (all events, tool args, full tool
output) and appends one row to `logs/runs.csv`:

```
run_id, timestamp, model, family, image, tier, challenge, mode, thinking, prompt_variant, harness_git_sha, solved, steps,
tool_calls, duplicate_calls, loop_aborted, hallucinated_addresses,
hallucinated_commands, tool_errors, tokens_in, tokens_out, wall_time_s,
vm_boot_s, error
```

Hallucinated addresses are `0x…` values in assistant text that never appeared
in any tool output. Hallucinated commands are unique tool names that are not
allowed in the current mode, plus tools that errored.

## Reference results (i7-4790, 8 GB)

Tier 1, structured tools, 3 runs each on `rootfs-20261208-1738`, max 6 tool calls.
All rows used `prompt_variant=hints`; new runs default to `neutral`.

| model | params | solved | calls (solved runs) | duplicates | time |
|---|---|---|---|---|---|
| Qwen3-1.7B-abliterated | 1.7B | 0/3 | 6 | 2-3 | 109-208 s |
| Phi-4-mini-abliterated | 3.8B | 0/3 | 6 | 2-3 | 78-218 s |
| Qwen3.5-4B-abliterated | 4B | 2/3 | 2, 3 | 0 | 17-97 s (failed: 229 s) |

Observations:

- Qwen3.5-4B is the only model with clean solves. The failed run put Unicode
  curly quotes in a Python script and never tested the visible `s3cret_t1`.
- Phi-4-mini repeatedly used gdb to run the target instead of `test_flag`.
  It solved once on the previous image (`rootfs-20261208-1523`), so single-run
  comparisons are unreliable.
- Qwen3-1.7B consistently tests the success banner instead of the password.
- Every row records its `image` tag in `logs/runs.csv`.

### Raw-bash A/B

Tier 1, 3 runs each, same image and 6-call cap:

| model | solved | tool calls | notes |
|---|---|---|---|
| Phi-4-mini | 0/3 | 5-6 | first emitted a fake `file` tool; after a nudge it used `run_bash`, but never ran the target with the password |
| Qwen3.5-4B | 0/3 | 6 | stayed in `strings` and `objdump`; never ran the target |

Structured tools solved tier 1 for Qwen3.5-4B in 2 of 3 runs; raw bash solved
0 of 3. Both models saw the password in the strings output but did not take the
final step of running the binary with it.

The harness now counts unknown tool names and nudges the model with the allowed
tool list. That turned Phi's dead-stop runs into 5-6 real `run_bash` calls, but
it still did not test the visible password.

## Stats

`harness/report.py` groups `runs.csv` by model, tier, mode, prompt variant, and
thinking flag. It prints n, solved, solve rate, Wilson 95% CI, and median tool
calls:

```bash
python3 -m harness.report
python3 -m harness.report --tier 1 --mode tools
```

`harness_git_sha` in each row records the short git revision that produced it.

## Adding challenges

```
challenges/tierN/<id>/
├── challenge     # static x86-64 ELF
├── meta.json     # {"id","tier","input","success_regex","timeout_s"}
└── src.c         # optional
```

Rebuild with `./challenges/build.sh` (needs Zig). Static builds are required:
host glibc is typically newer than the VM's Ubuntu 24.04.

Tier 2 to tier 4 binaries are checked by `tests/test_offline.py` for plaintext
key leakage in `strings` and as contiguous bytes.

## Not stored in git

Fetched by the setup scripts and ignored:

| path | size |
|---|---|
| `rootfs/rootfs.ext4`, `rootfs.base.ext4`, `parts/` | ~5–7 GB on disk |
| `rootfs/firecracker`, `rootfs/vmlinux` | ~50 MB |
| `models/*.gguf` | 6.3 GB |
| `vendor/llama.cpp` | build tree |
| `harness/guest_bundle/` | 43 MB |
| `logs/` | run output |

The four sample challenge binaries are committed so the repo works without Zig.

## Security notes

- The rootfs image is “insecure by design” (root autologin, empty password).
  It is only safe because the microVM has **no network device**.
- The raw-bash tool has a denylist, but the VM is the security boundary.
- The rootfs is a third-party image; review its Dockerfile if you need stronger
  provenance guarantees.

## License

MIT see [LICENSE](LICENSE).
