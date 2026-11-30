"""Tests for Matroska track discovery and subtitle extraction (local + HTTP server)."""

from __future__ import annotations

import json
import struct
import tempfile
import urllib.request
import zlib
from pathlib import Path

from host_server import ThreadedRangeServer
from mkv_parser import extract_mkv_audio_track, extract_mkv_subtitle_track, inspect_mkv_tracks


def _el(eid: bytes, data: bytes) -> bytes:
    sz = len(data)
    if sz < 0x7F:
        v = bytes([0x80 | sz])
    elif sz < 0x3FFF:
        v = struct.pack(">H", 0x4000 | sz)
    else:
        v = struct.pack(">I", 0x10000000 | sz)
    return eid + v + data


def _build_synthetic_mkv(*, tracks_after_attachments: bool = False) -> bytes:
    ebml_hdr = _el(b"\x1a\x45\xdf\xa3", _el(b"\x42\x86", b"\x01"))
    info = _el(b"\x15\x49\xa9\x66", _el(b"\x2a\xd7\xb1", struct.pack(">I", 1_000_000)))

    # Track 1: AC3 audio, Track 2: S_TEXT/UTF8 (SRT), Track 3: zlib-compressed S_HDMV/PGS
    t1 = _el(b"\xae", _el(b"\xd7", b"\x01") + _el(b"\x83", b"\x02") + _el(b"\x86", b"A_AC3") + _el(b"\x22\xb5\x9c", b"eng"))
    t2 = _el(b"\xae", _el(b"\xd7", b"\x02") + _el(b"\x83", b"\x11") + _el(b"\x86", b"S_TEXT/UTF8") + _el(b"\x22\xb5\x9c", b"eng") + _el(b"\x53\x6e", b"English SRT"))
    comp = _el(b"\x6d\x80", _el(b"\x62\x40", _el(b"\x50\x34", _el(b"\x42\x54", b"\x00"))))
    t3 = _el(b"\xae", _el(b"\xd7", b"\x03") + _el(b"\x83", b"\x11") + _el(b"\x86", b"S_HDMV/PGS") + _el(b"\x22\xb5\x9c", b"jpn") + comp)
    tracks = _el(b"\x16\x54\xae\x6b", t1 + t2 + t3)

    # Subtitle cues in BlockGroup
    blk_text = _el(b"\xa1", b"\x82\x03\xe8\x00" + b"Hello MKV!") + _el(b"\x9b", struct.pack(">H", 2000))
    bg_text = _el(b"\xa0", blk_text)

    pgs_raw = b"\x16\x00\x0b" + b"\x07\x80\x04\x38\x10\x00\x00\x00\x00\x00\x00"
    blk_pgs = _el(b"\xa1", b"\x83\x07\xd0\x00" + zlib.compress(pgs_raw))
    bg_pgs = _el(b"\xa0", blk_pgs)

    blk_aud = _el(b"\xa3", b"\x81\x00\x00\x00" + b"FAKE-AUDIO-FRAME")
    cluster = _el(b"\x1f\x43\xb6\x75", _el(b"\xe7", b"\x00") + blk_aud + bg_text + bg_pgs)

    if not tracks_after_attachments:
        seg_body = info + tracks + cluster
    else:
        big_att = _el(b"\x19\x41\xa4\x69", b"\x00" * (4_200_000))
        # Placeholder SeekHead with fixed length so Tracks offset is exact
        seek_pos_tracks = 128 + len(info) + len(big_att) + len(cluster)
        seek_pos_cluster = 128 + len(info) + len(big_att)
        seek1 = _el(b"\x4d\xbb", _el(b"\x53\xab", b"\x16\x54\xae\x6b") + _el(b"\x53\xac", struct.pack(">Q", seek_pos_tracks)))
        seek2 = _el(b"\x4d\xbb", _el(b"\x53\xab", b"\x1f\x43\xb6\x75") + _el(b"\x53\xac", struct.pack(">Q", seek_pos_cluster)))
        sh = _el(b"\x11\x4d\x9b\x74", seek1 + seek2)
        pad = _el(b"\xec", b"\x00" * (128 - len(sh) - 2))
        assert len(sh) + len(pad) == 128
        seg_body = sh + pad + info + big_att + cluster + tracks

    return ebml_hdr + _el(b"\x18\x53\x80\x67", seg_body)


def run_tests() -> None:
    for after in (False, True):
        data = _build_synthetic_mkv(tracks_after_attachments=after)
        with tempfile.NamedTemporaryFile(suffix=".mkv", delete=False) as tf:
            tf.write(data)
            p = Path(tf.name)
        try:
            meta = inspect_mkv_tracks(p)
            assert len(meta["audioTracks"]) == 1, meta
            assert len(meta["subTracks"]) == 2, meta
            assert meta["subTracks"][0]["kind"] == "text"
            assert meta["subTracks"][1]["kind"] == "pgs"

            ct_vtt, vtt_b = extract_mkv_subtitle_track(p, 2)
            vtt = vtt_b.decode("utf-8")
            assert "WEBVTT" in vtt and "Hello MKV!" in vtt, vtt

            ct_pgs, pgs_b = extract_mkv_subtitle_track(p, 3)
            assert pgs_b[:4] == b"CRPG" and len(pgs_b) > 16

            ct_aud, aud_b = extract_mkv_audio_track(p, 1)
            assert aud_b[:4] == b"\x1a\x45\xdf\xa3" and b"FAKE-AUDIO-FRAME" in aud_b and b"Hello MKV!" not in aud_b

            if not after:
                srv = ThreadedRangeServer()
                try:
                    port = srv.start(p)
                    base = f"http://127.0.0.1:{port}/{srv.token}"
                    with urllib.request.urlopen(f"{base}/mkv_tracks.json", timeout=5) as r:
                        j = json.loads(r.read().decode("utf-8"))
                        assert len(j["subTracks"]) == 2
                    with urllib.request.urlopen(f"{base}/mkv_sub/2", timeout=5) as r:
                        assert "Hello MKV!" in r.read().decode("utf-8")
                    with urllib.request.urlopen(f"{base}/mkv_sub/3", timeout=5) as r:
                        assert r.read()[:4] == b"CRPG"
                    areq = urllib.request.Request(f"{base}/mkv_audio/1", headers={"Range": "bytes=0-15"})
                    with urllib.request.urlopen(areq, timeout=5) as r:
                        assert r.status == 206 and r.read(4) == b"\x1a\x45\xdf\xa3"
                finally:
                    srv.stop()
            print(f"PASS synthetic MKV (tracks_after_attachments={after})")
        finally:
            p.unlink(missing_ok=True)

    real = Path(r"C:\Users\nmhim\Downloads\Thor.2011.1080p.BluRay.10Bit.X265.DD.5.1-Chivaman.mkv")
    if real.is_file():
        meta = inspect_mkv_tracks(real)
        assert len(meta["audioTracks"]) == 2
        assert len(meta["subTracks"]) == 10
        assert all(s["kind"] == "pgs" for s in meta["subTracks"])
        print(f"PASS real MKV: {len(meta['audioTracks'])} audio, {len(meta['subTracks'])} PGS sub tracks")


if __name__ == "__main__":
    run_tests()
