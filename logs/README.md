# logs

Not committed (except this file). Each run writes:

- `runs/<run-id>.jsonl` full event stream: assistant messages, every tool
  call and full tool output, nudges, loop aborts, hallucinations, result.
- `runs/<run-id>/serial.log` raw guest serial console.
- `runs.csv` one aggregate row per run:

```
run_id, timestamp, model, family, image, tier, challenge, mode, thinking, solved, steps,
tool_calls, duplicate_calls, loop_aborted, hallucinated_addresses,
hallucinated_commands, tool_errors, tokens_in, tokens_out, wall_time_s,
vm_boot_s, error
```

`image` is the rootfs release tag (`rootfs/.release-tag`) used for the run.
`thinking=1` means the model was asked to emit a reasoning block.

`run_matrix.sh` also writes `llama-<model>.log` here.
