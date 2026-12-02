"""Download the pinned public Wiki snapshot, with checksums and resumable ranges."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import time
from pathlib import Path
import urllib.request

URL = "https://github.com/cristinakity/offline-stardew-valley-wiki/releases/download/v2.0.0/wiki-content-20260811T015121Z-7206e5e0cacc.tar.zst"
SIZE = 675027178
SHA256 = "9b7a965819651aa78639c4c8c3b83e0136ea0c976add9dea834b959ae277313f"


def enable_system_trust():
    if os.name == "nt":
        try:
            from pip._vendor import truststore
            truststore.inject_into_ssl()
        except ImportError:
            pass


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def download(output: Path, workers=4):
    enable_system_trust()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and digest(output) == SHA256:
        print("Pinned Wiki snapshot already verified.", flush=True)
        return
    chunk_size = (SIZE + workers - 1) // workers

    def fetch(index):
        start = index * chunk_size
        end = min(SIZE, start + chunk_size) - 1
        part = output.with_suffix(f".part{index}")
        expected = end - start + 1
        for attempt in range(4):
            existing = part.stat().st_size if part.exists() else 0
            if existing == expected:
                return part
            if existing > expected:
                raise RuntimeError("Unexpected oversized partial download")
            headers = {"User-Agent": "StardewGuideCourseProject/1.0", "Range": f"bytes={start + existing}-{end}"}
            try:
                with urllib.request.urlopen(urllib.request.Request(URL, headers=headers), timeout=90) as response:
                    if response.status != 206:
                        raise RuntimeError(f"Server did not honor a byte range (HTTP {response.status})")
                    with part.open("ab") as target:
                        while block := response.read(1024 * 1024):
                            target.write(block)
                if part.stat().st_size != expected:
                    raise RuntimeError("Incomplete download range")
                print(f"Downloaded part {index + 1}/{workers}", flush=True)
                return part
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

    started = time.monotonic()
    print(f"Downloading {SIZE:,} bytes from the pinned public Wiki release ({workers} ranges).", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        parts = list(executor.map(fetch, range(workers)))
    temporary = output.with_suffix(".assembling")
    with temporary.open("wb") as target:
        for part in parts:
            with part.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    target.write(block)
    actual = digest(temporary)
    if actual != SHA256:
        raise RuntimeError(f"Snapshot checksum mismatch: {actual}")
    temporary.replace(output)
    for part in parts:
        part.unlink()
    print(json.dumps({"output": str(output), "sha256": actual, "elapsed_seconds": round(time.monotonic() - started, 1)}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("data/raw/wiki-content.tar.zst"))
    parser.add_argument("--workers", type=int, choices=(1, 2, 4, 8), default=4)
    args = parser.parse_args()
    download(args.output, args.workers)
