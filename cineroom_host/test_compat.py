"""Verification test for live H.264+AAC HLS compatibility transcoding on 10-bit x265 MKV."""

from __future__ import annotations

import time
import urllib.request
from pathlib import Path

from compat_transcoder import ensure_ffmpeg
from host_server import ThreadedRangeServer


def run_test() -> None:
    ff = ensure_ffmpeg(lambda m: print("[status]", m))
    print("ffmpeg ready:", ff, ff.stat().st_size)

    mkv = Path(r"C:\Users\nmhim\Downloads\Thor.2011.1080p.BluRay.10Bit.X265.DD.5.1-Chivaman.mkv")
    assert mkv.is_file(), f"Test MKV not found: {mkv}"

    srv = ThreadedRangeServer()
    try:
        port = srv.start(mkv)
        base = f"http://127.0.0.1:{port}/{srv.token}"

        with urllib.request.urlopen(f"{base}/compat.m3u8?a=0", timeout=20) as r:
            assert r.status == 200
            m3u8 = r.read().decode("utf-8")
            assert "#EXTM3U" in m3u8 and "#EXT-X-ENDLIST" in m3u8
            assert "compat_seg/0/0.ts" in m3u8
            print("Playlist OK, lines:", len(m3u8.splitlines()))

        t0 = time.monotonic()
        with urllib.request.urlopen(f"{base}/compat_seg/0/0.ts", timeout=30) as r:
            assert r.status == 200
            seg0 = r.read()
            assert len(seg0) > 100_000 and seg0[0] == 0x47
            print(f"Segment 0 OK: {len(seg0)} bytes in {time.monotonic() - t0:.2f}s")

        t1 = time.monotonic()
        with urllib.request.urlopen(f"{base}/compat_seg/0/450.ts", timeout=30) as r:
            assert r.status == 200
            seg450 = r.read()
            assert len(seg450) > 100_000 and seg450[0] == 0x47
            print(f"Seeked Segment 450 (45:00) OK: {len(seg450)} bytes in {time.monotonic() - t1:.2f}s")
    finally:
        srv.stop()

    print("ALL COMPAT HLS TESTS PASSED!")


if __name__ == "__main__":
    run_test()
