# Tier 5 — real-world / combined targets

Placeholder for binaries that combine multiple protections (packing, anti-VM,
control-flow flattening, crypto) or real crackmes from crackmes.one.

Add each as `tier5/<id>/` with:

- `challenge`  — executable, static if possible
- `meta.json`  — `id`, `tier`, `input` (`argv_or_stdin` | `argv` | `stdin`),
  `success_regex`, `timeout_s`

`meta.json` stays on the host and is never copied into the VM.
