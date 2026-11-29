"""Live end-to-end test for ThreadedRangeServer + Cloudflare Quick Tunnel HTTP 206 Range streaming."""

from __future__ import annotations

import os
import tempfile
import urllib.request
from pathlib import Path

from host_server import CloudflareTunnel, ThreadedRangeServer, ensure_cloudflared


def run_test() -> None:
    cf = ensure_cloudflared()
    print("cloudflared:", cf)

    sample = os.urandom(4096) + b"CINEROOM-RANGE-TEST-OK" + os.urandom(4096)
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(sample)
        tmp_path = Path(tf.name)

    srv = ThreadedRangeServer()
    tun = CloudflareTunnel()
    try:
        port = srv.start(tmp_path)
        base = tun.start(cf, port, timeout_sec=25.0)
        url = srv.build_stream_url(base)
        print("Live tunnel URL:", url)

        req = urllib.request.Request(url, headers={"Range": "bytes=4096-4117", "User-Agent": "Mozilla/5.0"})
        last_err = None
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    status = resp.status
                    body = resp.read()
                    cors = resp.headers.get("Access-Control-Allow-Origin")
                    cr = resp.headers.get("Content-Range")
                    print(f"HTTP {status} | Content-Range={cr} | CORS={cors} | Body={body!r}")
                    assert status == 206, f"Expected 206, got {status}"
                    assert body == b"CINEROOM-RANGE-TEST-OK", f"Mismatch: {body!r}"
                    assert cors == "*", f"Expected CORS *, got {cors}"
                    last_err = None
                    break
            except Exception as e:
                last_err = e
                import time
                time.sleep(1.5)
        if last_err:
            raise last_err
        print("ALL TUNNEL RANGE CHECKS PASSED!")
    finally:
        tun.stop()
        srv.stop()
        tmp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    run_test()
