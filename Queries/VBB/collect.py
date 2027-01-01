import argparse
import gzip
import urllib.request
import urllib.error
import os

from pathlib import Path

FEED_URL = "https://production.gtfsrt.vbb.de/data"
OUTPUT_PATH = Path("Output/vbb/collected")
TIMEOUT_S = 30.0
DEFAULT_MAX_RETRIES = 3
USER_AGENT = os.environ.get('VBB_USER_AGENT', 'MobilityNebula-BerlinTwin/0.1 (+https://github.com/nebulastream/nebulastream)')



def fetch_url(url: str, user_agent: str, timeout_s: float, accept_encoding: str | None = "gzip", 
              etag: str | None = None, last_modified: str | None = None):
    headers = {"User-Agent": user_agent}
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


def main():
    status, resp_headers, payload = fetch_url(FEED_URL, USER_AGENT, TIMEOUT_S)
    if status == 200:
        OUTPUT_PATH.mkdir(parents=True, exist_ok=True)
        output_file = OUTPUT_PATH / "vbb_feed.pb"
        with open(output_file, "wb") as f:
            f.write(payload)
        print(f"Saved feed to {output_file}")



if __name__ == "__main__":
    main()