"""Scheduled collector script. Collects VBB snapshots and saves them to disk."""

import argparse
import gzip
import urllib.request
import urllib.error
import os
import datetime as dt
import hashlib
import signal
import threading
import time

from pathlib import Path

FEED_URL = "https://production.gtfsrt.vbb.de/data"
OUTPUT_PATH = Path("Output/vbb/collected")
INTERVAL_S = 30.0
TIMEOUT_S = 30.0
DEFAULT_MAX_RETRIES = 3
USER_AGENT = os.environ.get('VBB_USER_AGENT', 'MobilityNebula-BerlinTwin/0.1 (+https://github.com/nebulastream/nebulastream)')



def fetch_url(url: str, user_agent: str, timeout_s: float, accept_encoding: str | None = "gzip", 
              etag: str | None = None, last_modified: str | None = None):
    headers = {"User-Agent": user_agent}
    # gzip by default to avoid VBB's rate limit
    if accept_encoding:
        headers["Accept-Encoding"] = accept_encoding
    if etag:
        headers["If-None-Match"] = etag
    elif last_modified:
        headers["If-Modified-Since"] = last_modified

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            status = resp.status or 200
            resp_headers = {"Content-Encoding": resp.headers.get("Content-Encoding", ""), "ETag": resp.headers.get("ETag", "")}
            payload = resp.read()
            payload = gzip.decompress(payload) if resp_headers["Content-Encoding"].strip().lower() in ("gzip", "x-gzip") else payload
            # HTML error/proxy pages and empty responses can return with status 200 
            if not payload or payload[:256].lstrip().lower().startswith((b"<!doctype html", b"<html")):
                raise ValueError(f"Unexpected payload: {payload[:100]}...")
            print(status, resp_headers, len(payload))
            return status, resp_headers, payload
    except urllib.error.HTTPError as err:
        hdrs = err.headers or {}
        resp_headers = {"Content-Encoding": hdrs.get("Content-Encoding", ""), "ETag": hdrs.get("ETag", "")}
        payload = err.read()
        if resp_headers["Content-Encoding"].strip().lower() in ("gzip", "x-gzip") and payload:
            payload = gzip.decompress(payload)
        print(err.code, resp_headers, len(payload))
        return err.code, resp_headers, payload

def save_snapshot(payload: bytes) -> Path:
    # avoid overwriting files, no timezone issues, save disk space and set up for deduplication later
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    short_sha = hashlib.sha256(payload).hexdigest()[:12]
    output_file = OUTPUT_PATH / f"realtime_{stamp}_{short_sha}.pb.gz"
    output_file.write_bytes(gzip.compress(payload, compresslevel=6))
    return output_file


def main():
    OUTPUT_PATH.mkdir(parents=True, exist_ok=True)
    stop_event = threading.Event()

    def handle_signal(signum, _frame) -> None:
        print(f"\nReceived signal {signum}; stopping cleanly...")
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_signal)

    while not stop_event.is_set():
        started = time.monotonic()
        try: 
            status, resp_headers, payload = fetch_url(FEED_URL, USER_AGENT, TIMEOUT_S)
            if status == 200:
                saved = save_snapshot(payload)
                print(f"[200] saved -> {saved.name} (etag={resp_headers['ETag'] or '-'})")
            else:
                print(f"[{status}] skipped write")
        except Exception as exc:
            print(f"Poll failed: {exc}")

        # keep the schedule when a poll takes longer than usual
        elapsed = time.monotonic() - started
        wait_s = max(0.0, INTERVAL_S - elapsed)
        # stop instantly without cutting off an active write
        stop_event.wait(wait_s)

    print("Stopped cleanly.")


if __name__ == "__main__":
    main()