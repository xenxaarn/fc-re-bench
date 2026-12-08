#!/usr/bin/env python3
"""Multi-connection HTTP range downloader with resume + size/sha256 verification.

Usage: dl_parallel.py URL OUT TOTAL_BYTES [SHA256] [THREADS] [MAX_BYTES]
"""
import hashlib
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

UA = {"User-Agent": "fc-re-bench/1.0"}


def fetch_chunk(url, start, end, path, retries=12):
    want = end - start + 1
    for attempt in range(retries):
        have = os.path.getsize(path) if os.path.exists(path) else 0
        if have == want:
            return path
        if have > want:
            os.remove(path)
            have = 0
        headers = dict(UA)
        headers["Range"] = "bytes=%d-%d" % (start + have, end)
        try:
            with requests.get(url, headers=headers, stream=True,
                              timeout=(30, 120)) as r:
                if r.status_code != 206:
                    raise RuntimeError("HTTP %d" % r.status_code)
                with open(path, "ab") as f:
                    for block in r.iter_content(1 << 20):
                        if block:
                            f.write(block)
        except Exception as exc:  # noqa: BLE001
            if attempt == retries - 1:
                raise RuntimeError("chunk %d-%d failed: %s" % (start, end, exc))
            time.sleep(min(30, 2 * (attempt + 1)))
    if os.path.getsize(path) != want:
        raise RuntimeError("chunk %d-%d incomplete" % (start, end))
    return path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    url, out, total = sys.argv[1], sys.argv[2], int(sys.argv[3])
    want_sha = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] != "-" else ""
    threads = int(sys.argv[5]) if len(sys.argv) > 5 else 6
    max_bytes = int(sys.argv[6]) if len(sys.argv) > 6 else total
    target = min(total, max_bytes)

    have = os.path.getsize(out) if os.path.exists(out) else 0
    if have > target:
        print("existing file larger than target; refusing to touch it", file=sys.stderr)
        return 1
    if have == target:
        print("already complete: %s (%d bytes)" % (out, have))
    else:
        remaining = target - have
        n = max(1, min(threads, math.ceil(remaining / (1 << 20))))
        chunk = math.ceil(remaining / n)
        ranges = []
        for i in range(n):
            start = have + i * chunk
            end = min(target - 1, start + chunk - 1)
            if start <= end:
                ranges.append((i, start, end))
        print("downloading %s bytes %d..%d in %d ranges" % (
            os.path.basename(out), have, target - 1, len(ranges)))
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=len(ranges)) as pool:
            futs = {
                pool.submit(fetch_chunk, url, s, e, out + ".chunk%d" % i): i
                for i, s, e in ranges
            }
            for fut in as_completed(futs):
                fut.result()
        for i, s, e in ranges:
            path = out + ".chunk%d" % i
            with open(out, "ab") as dst, open(path, "rb") as src:
                while True:
                    block = src.read(1 << 20)
                    if not block:
                        break
                    dst.write(block)
            os.remove(path)
        dt = time.time() - t0
        got = target - have
        print("done: %d bytes in %.1fs (%.0f KB/s)" % (got, dt, got / dt / 1024))

    size = os.path.getsize(out)
    if size != target:
        print("SIZE MISMATCH: %d != %d" % (size, target), file=sys.stderr)
        return 1
    if want_sha:
        print("verifying sha256...")
        got = sha256(out)
        if got != want_sha:
            print("SHA256 MISMATCH: %s != %s" % (got, want_sha), file=sys.stderr)
            return 1
        print("sha256 ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
