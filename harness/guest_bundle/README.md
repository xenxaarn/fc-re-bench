# guest bundle

`scripts/fetch_guest_bundle.sh` extracts the official radare2 6.2.6 `.deb` here
(about 43 MB, not committed).

Why: the released sandbox image installs radare2 from `/tmp/radare2` with the
default `symstall` target, so its `/usr/local/bin/r2` symlinks are dangling once
the source tree is deleted. The harness prefers the image's system `r2` when it
works and falls back to this relocatable copy otherwise.

The builder fix is in `xenxaarn/cyber-sandbox-image` (commit `8a78338`).
