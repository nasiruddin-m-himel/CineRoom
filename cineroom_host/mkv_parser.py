"""Pure-Python Matroska (MKV) track parser and fast subtitle extractor."""

from __future__ import annotations

import os
import re
import struct
import zlib
from pathlib import Path
from typing import Any, Callable


def _read_vint(buf: bytes | memoryview, pos: int, keep_marker: bool = False) -> tuple[int, int, bool] | None:
    n = len(buf)
    if pos >= n:
        return None
    b0 = buf[pos]
    if b0 == 0:
        return None
    if b0 & 0x80:
        ln, mask = 1, 0x80
    elif b0 & 0x40:
        ln, mask = 2, 0x40
    elif b0 & 0x20:
        ln, mask = 3, 0x20
    elif b0 & 0x10:
        ln, mask = 4, 0x10
    elif b0 & 0x08:
        ln, mask = 5, 0x08
    elif b0 & 0x04:
        ln, mask = 6, 0x04
    elif b0 & 0x02:
        ln, mask = 7, 0x02
    else:
        ln, mask = 8, 0x01
    if pos + ln > n:
        return None
    val = b0 if keep_marker else (b0 & (mask - 1))
    all_ones = (not keep_marker) and ((b0 & (mask - 1)) == (mask - 1))
    for i in range(1, ln):
        b = buf[pos + i]
        val = (val << 8) | b
        if not keep_marker and b != 0xFF:
            all_ones = False
    return val, ln, all_ones


def _read_uint(buf: bytes | memoryview, pos: int, ln: int) -> int:
    v = 0
    for b in buf[pos : pos + ln]:
        v = (v << 8) | b
    return v


def _read_str(buf: bytes | memoryview, pos: int, ln: int) -> str:
    return bytes(buf[pos : pos + ln]).decode("utf-8", errors="replace").rstrip("\x00").strip()


def _parse_content_encodings(buf: bytes | memoryview, start: int, end: int) -> tuple[int, bytes]:
    """Return (comp_algo, comp_settings): -1=none, 0=zlib, 3=header_strip."""
    algo = -1
    settings = b""
    p = start
    while p < end:
        id_o = _read_vint(buf, p, True)
        if not id_o:
            break
        sz_o = _read_vint(buf, p + id_o[1], False)
        if not sz_o:
            break
        ds = p + id_o[1] + sz_o[1]
        de = min(end, ds + sz_o[0])
        eid = id_o[0]
        if eid in (0x6240, 0x5034):  # ContentEncoding / ContentCompression
            sub_algo, sub_set = _parse_content_encodings(buf, ds, de)
            if sub_algo >= 0:
                algo = sub_algo
            if sub_set:
                settings = sub_set
        elif eid == 0x4254:  # ContentCompAlgo
            algo = _read_uint(buf, ds, de - ds)
        elif eid == 0x4255:  # ContentCompSettings
            settings = bytes(buf[ds:de])
        p = de
    return algo, settings


def _parse_tracks_element(
    buf: bytes | memoryview, start: int, end: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[int, tuple[int, bytes]], dict[int, bytes]]:
    audio_tracks: list[dict[str, Any]] = []
    sub_tracks: list[dict[str, Any]] = []
    encodings: dict[int, tuple[int, bytes]] = {}
    raw_entries: dict[int, bytes] = {}
    p = start
    while p < end:
        id_o = _read_vint(buf, p, True)
        if not id_o:
            break
        sz_o = _read_vint(buf, p + id_o[1], False)
        if not sz_o:
            break
        ds = p + id_o[1] + sz_o[1]
        de = min(end, ds + sz_o[0])
        if id_o[0] == 0xAE:  # TrackEntry
            ep = ds
            tnum = 0
            ttype = 0
            codec = ""
            lang = ""
            name = ""
            comp = (-1, b"")
            while ep < de:
                fid = _read_vint(buf, ep, True)
                if not fid:
                    break
                fsz = _read_vint(buf, ep + fid[1], False)
                if not fsz:
                    break
                fds = ep + fid[1] + fsz[1]
                fde = min(de, fds + fsz[0])
                fv = fid[0]
                if fv == 0xD7:
                    tnum = _read_uint(buf, fds, fde - fds)
                elif fv == 0x83:
                    ttype = _read_uint(buf, fds, fde - fds)
                elif fv == 0x86:
                    codec = _read_str(buf, fds, fde - fds)
                elif fv in (0x22B59C, 0x22B59D) and not lang:
                    lang = _read_str(buf, fds, fde - fds)
                elif fv == 0x536E:
                    name = _read_str(buf, fds, fde - fds)
                elif fv == 0x6D80:  # ContentEncodings
                    comp = _parse_content_encodings(buf, fds, fde)
                ep = fde
            if tnum:
                clean_lang = "" if lang in ("", "und") else lang
                short_codec = re.sub(r"^[AS]_", "", codec)
                parts = [x for x in (name, clean_lang.upper() if clean_lang else "", short_codec) if x]
                label = " • ".join(parts) if parts else f"Track {tnum}"
                if ttype == 2:
                    audio_tracks.append({
                        "index": len(audio_tracks),
                        "trackNum": tnum,
                        "label": label,
                        "lang": clean_lang.lower(),
                        "codec": codec,
                    })
                    raw_entries[tnum] = bytes(buf[p:de])
                elif ttype == 17:
                    if re.match(r"^S_TEXT/", codec, re.IGNORECASE) or "WEBVTT" in codec.upper():
                        kind = "text"
                    elif codec.upper() == "S_HDMV/PGS":
                        kind = "pgs"
                    else:
                        kind = "other"
                    sub_tracks.append({
                        "index": len(sub_tracks),
                        "trackNum": tnum,
                        "label": label,
                        "lang": clean_lang.lower(),
                        "codec": codec,
                        "kind": kind,
                        "isText": kind == "text",
                    })
                    if comp[0] >= 0:
                        encodings[tnum] = comp
        p = de
    return audio_tracks, sub_tracks, encodings, raw_entries


def _parse_seek_head(buf: bytes | memoryview, start: int, end: int) -> dict[int, int]:
    """Return {element_id: segment_relative_offset}."""
    out: dict[int, int] = {}
    p = start
    while p < end:
        id_o = _read_vint(buf, p, True)
        if not id_o:
            break
        sz_o = _read_vint(buf, p + id_o[1], False)
        if not sz_o:
            break
        ds = p + id_o[1] + sz_o[1]
        de = min(end, ds + sz_o[0])
        if id_o[0] == 0x4DBB:  # Seek
            sp = ds
            seek_id = 0
            seek_pos = -1
            while sp < de:
                fid = _read_vint(buf, sp, True)
                if not fid:
                    break
                fsz = _read_vint(buf, sp + fid[1], False)
                if not fsz:
                    break
                fds = sp + fid[1] + fsz[1]
                fde = min(de, fds + fsz[0])
                if fid[0] == 0x53AB:
                    seek_id = _read_uint(buf, fds, fde - fds)
                elif fid[0] == 0x53AC:
                    seek_pos = _read_uint(buf, fds, fde - fds)
                sp = fde
            if seek_id and seek_pos >= 0 and seek_id not in out:
                out[seek_id] = seek_pos
        p = de
    return out


def inspect_mkv_tracks(path: str | Path) -> dict[str, Any]:
    """Parse MKV header tracks and encoding metadata, following SeekHead if needed."""
    p = Path(path)
    fsize = p.stat().st_size
    read_head = min(fsize, 4 * 1024 * 1024)
    with p.open("rb") as fh:
        buf = fh.read(read_head)

    timestamp_scale = 1_000_000
    duration_raw = 0.0
    first_cluster_pos = -1
    segment_data_start = 0
    audio_tracks: list[dict[str, Any]] = []
    sub_tracks: list[dict[str, Any]] = []
    encodings: dict[int, tuple[int, bytes]] = {}
    raw_entries: dict[int, bytes] = {}
    ebml_raw = b""
    info_raw = b""
    seeks: dict[int, int] = {}

    pos = 0
    while pos < len(buf) - 4:
        id_o = _read_vint(buf, pos, True)
        if not id_o:
            break
        sz_o = _read_vint(buf, pos + id_o[1], False)
        if not sz_o:
            break
        ds = pos + id_o[1] + sz_o[1]
        eid = id_o[0]
        if eid == 0x18538067:  # Segment
            segment_data_start = ds
            pos = ds
            continue
        if eid == 0x1F43B675:  # Cluster
            first_cluster_pos = pos
            break
        de = len(buf) if sz_o[2] else ds + sz_o[0]
        if eid == 0x1A45DFA3 and not sz_o[2]:  # EBML Header
            ebml_raw = bytes(buf[pos:min(len(buf), de)])
        elif eid == 0x114D9B74:  # SeekHead
            seeks.update(_parse_seek_head(buf, ds, min(len(buf), de)))
        elif eid == 0x1549A966:  # Info
            if not sz_o[2]:
                info_raw = bytes(buf[pos:min(len(buf), de)])
            ip = ds
            iend = min(len(buf), de)
            while ip < iend:
                fid = _read_vint(buf, ip, True)
                if not fid:
                    break
                fsz = _read_vint(buf, ip + fid[1], False)
                if not fsz:
                    break
                fds = ip + fid[1] + fsz[1]
                fde = min(iend, fds + fsz[0])
                if fid[0] == 0x2AD7B1:
                    timestamp_scale = _read_uint(buf, fds, fde - fds) or 1_000_000
                elif fid[0] == 0x4489:  # Duration (float32 or float64)
                    ln = fde - fds
                    if ln == 4:
                        duration_raw = struct.unpack_from(">f", buf, fds)[0]
                    elif ln == 8:
                        duration_raw = struct.unpack_from(">d", buf, fds)[0]
                ip = fde
        elif eid == 0x1654AE6B:  # Tracks
            audio_tracks, sub_tracks, encodings, raw_entries = _parse_tracks_element(buf, ds, min(len(buf), de))
        if sz_o[2]:
            break
        pos = de

    # Follow SeekHead for Tracks / Info / Cluster if skipped past initial buffer
    with p.open("rb") as fh:
        if not sub_tracks and not audio_tracks and 0x1654AE6B in seeks:
            tpos = segment_data_start + seeks[0x1654AE6B]
            if 0 <= tpos < fsize - 4:
                fh.seek(tpos)
                thdr = fh.read(16)
                id_o = _read_vint(thdr, 0, True)
                sz_o = _read_vint(thdr, id_o[1], False) if id_o else None
                if id_o and sz_o and id_o[0] == 0x1654AE6B and not sz_o[2]:
                    fh.seek(tpos + id_o[1] + sz_o[1])
                    tbuf = fh.read(min(sz_o[0], 2 * 1024 * 1024))
                    audio_tracks, sub_tracks, encodings, raw_entries = _parse_tracks_element(tbuf, 0, len(tbuf))

        if first_cluster_pos < 0 and 0x1F43B675 in seeks:
            first_cluster_pos = segment_data_start + seeks[0x1F43B675]

    return {
        "timestampScale": timestamp_scale,
        "durationSec": max(0.0, duration_raw * (timestamp_scale / 1e9)),
        "firstClusterPos": first_cluster_pos,
        "audioTracks": audio_tracks,
        "subTracks": sub_tracks,
        "_encodings": encodings,
        "_ebmlRaw": ebml_raw,
        "_infoRaw": info_raw,
        "_trackEntryRaw": raw_entries,
    }


def _decode_payload(raw: bytes, enc: tuple[int, bytes] | None) -> bytes:
    if not enc:
        return raw
    algo, settings = enc
    if algo == 0:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            return raw
    if algo == 3 and settings:
        return settings + raw
    return raw


def _clean_sub_text(raw: str, codec: str) -> str:
    txt = raw
    if re.search(r"ASS|SSA", codec, re.IGNORECASE):
        parts = raw.split(",", 8)
        if len(parts) >= 9:
            txt = parts[8]
        txt = re.sub(r"\{[^}]*\}", "", txt)
    return txt.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()


def _fmt_vtt_ts(ms: float) -> str:
    t = max(0, int(round(ms)))
    h = t // 3_600_000
    m = (t % 3_600_000) // 60_000
    s = (t % 60_000) // 1000
    r = t % 1000
    return f"{h:02d}:{m:02d}:{s:02d}.{r:03d}"


def extract_mkv_subtitle_track(
    path: str | Path,
    track_num: int,
    on_progress: Callable[[int], None] | None = None,
) -> tuple[str, bytes]:
    """Scan an MKV for one subtitle trackNum and return (content_type, payload_bytes)."""
    meta = inspect_mkv_tracks(path)
    sub_info = next((s for s in meta["subTracks"] if s["trackNum"] == track_num), None)
    if sub_info is None:
        raise ValueError(f"Subtitle track {track_num} not found in MKV")

    kind = sub_info["kind"]
    if kind not in ("text", "pgs"):
        raise ValueError(f"Subtitle codec {sub_info['codec']} cannot be rendered in browser")

    first_cluster = meta["firstClusterPos"]
    if first_cluster < 0:
        raise ValueError("MKV has no Cluster data")

    ms_scale = (meta["timestampScale"] or 1_000_000) / 1e6
    enc = meta["_encodings"].get(track_num)
    codec = sub_info["codec"]

    p = Path(path)
    fsize = p.stat().st_size
    CHUNK = 8 * 1024 * 1024

    cues: list[tuple[float, float, bytes]] = []
    cluster_ts_ms = 0.0
    last_pct = -1

    with p.open("rb") as fh:
        pos = first_cluster
        buf_start = -1
        buf = b""
        mv = memoryview(b"")

        def ensure(offset: int, need: int) -> int | None:
            nonlocal buf_start, buf, mv
            if offset >= fsize:
                return None
            if buf_start < 0 or offset < buf_start or offset + need > buf_start + len(buf):
                fh.seek(offset)
                read_len = max(need, CHUNK)
                buf = fh.read(read_len)
                mv = memoryview(buf)
                buf_start = offset
                if not buf:
                    return None
            return offset - buf_start

        while pos < fsize - 4:
            rel = ensure(pos, 16)
            if rel is None or rel + 4 > len(buf):
                break
            id_o = _read_vint(mv, rel, True)
            if not id_o:
                break
            sz_o = _read_vint(mv, rel + id_o[1], False)
            if not sz_o:
                break
            eid, idl, _ = id_o
            sz, szl, unk = sz_o
            ds = pos + idl + szl

            pct = int((pos / fsize) * 100)
            if on_progress and pct >= last_pct + 5:
                last_pct = pct
                on_progress(pct)

            if eid == 0x1F43B675:  # Cluster container
                pos = ds
                continue
            if unk:
                # Unknown-size container inside segment
                pos = ds
                continue

            if eid == 0xE7:  # Cluster Timestamp
                r2 = ensure(ds, sz)
                if r2 is not None and r2 + sz <= len(buf):
                    cluster_ts_ms = _read_uint(mv, r2, sz) * ms_scale
            elif eid == 0xA3:  # SimpleBlock
                r2 = ensure(ds, min(sz, 12))
                if r2 is not None:
                    tv = _read_vint(mv, r2, False)
                    if tv and tv[0] == track_num:
                        rfull = ensure(ds, sz)
                        if rfull is not None and rfull + sz <= len(buf) and sz > tv[1] + 3:
                            rel_ts = struct.unpack_from(">h", mv, rfull + tv[1])[0] * ms_scale
                            raw_pay = _decode_payload(bytes(mv[rfull + tv[1] + 3 : rfull + sz]), enc)
                            cues.append((cluster_ts_ms + rel_ts, 3500.0, raw_pay))
            elif eid == 0xA0:  # BlockGroup
                rfull = ensure(ds, sz)
                if rfull is not None and rfull + sz <= len(buf):
                    gp = rfull
                    gend = rfull + sz
                    matched_pay: bytes | None = None
                    start_ms = 0.0
                    dur_ms = 3500.0
                    while gp < gend:
                        gid = _read_vint(mv, gp, True)
                        if not gid:
                            break
                        gsz = _read_vint(mv, gp + gid[1], False)
                        if not gsz:
                            break
                        gds = gp + gid[1] + gsz[1]
                        gde = min(gend, gds + gsz[0])
                        if gid[0] == 0xA1:  # Block
                            tv = _read_vint(mv, gds, False)
                            if tv and tv[0] == track_num and gde > gds + tv[1] + 3:
                                start_ms = cluster_ts_ms + struct.unpack_from(">h", mv, gds + tv[1])[0] * ms_scale
                                matched_pay = _decode_payload(bytes(mv[gds + tv[1] + 3 : gde]), enc)
                            else:
                                break
                        elif gid[0] == 0x9B and matched_pay is not None:  # BlockDuration
                            dur_ms = _read_uint(mv, gds, gde - gds) * ms_scale
                        gp = gde
                    if matched_pay is not None:
                        cues.append((start_ms, max(500.0, dur_ms), matched_pay))
            pos = ds + sz

    cues.sort(key=lambda c: c[0])

    if kind == "text":
        vtt_lines = ["WEBVTT\n"]
        for start_ms, dur_ms, pay in cues:
            txt = _clean_sub_text(pay.decode("utf-8", errors="replace"), codec)
            if txt:
                vtt_lines.append(f"{_fmt_vtt_ts(start_ms)} --> {_fmt_vtt_ts(start_ms + dur_ms)}\n{txt}\n")
        return "text/vtt; charset=utf-8", "\n".join(vtt_lines).encode("utf-8")

    # PGS binary packet stream: b"CRPG" + [float64_le startMs, uint32_le len, payload]...
    out = bytearray(b"CRPG")
    for start_ms, _dur_ms, pay in cues:
        out.extend(struct.pack("<dI", start_ms, len(pay)))
        out.extend(pay)
    return "application/octet-stream", bytes(out)


def _ebml_size(n: int) -> bytes:
    if n < 0x0FFFFFFE:
        return struct.pack(">I", 0x10000000 | n)
    return struct.pack(">Q", 0x0100000000000000 | n)


def extract_mkv_audio_track(path: str | Path, track_num: int) -> tuple[str, bytes]:
    """Remux a single MKV audio track into a standalone audio/x-matroska container."""
    meta = inspect_mkv_tracks(path)
    track_entry = meta["_trackEntryRaw"].get(track_num)
    if not track_entry:
        raise ValueError(f"Audio track {track_num} not found in MKV")
    first_cluster = meta["firstClusterPos"]
    if first_cluster < 0:
        raise ValueError("MKV has no Cluster data")

    ebml_hdr = meta["_ebmlRaw"] or (
        b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04"
        b"\x42\xf3\x81\x08\x42\x82\x88matroska\x42\x87\x81\x04\x42\x85\x81\x02"
    )
    info_raw = meta["_infoRaw"] or (
        b"\x15\x49\xa9\x66\x86\x2a\xd7\xb1\x83" + struct.pack(">I", meta["timestampScale"])[1:]
    )
    tracks_el = b"\x16\x54\xae\x6b" + _ebml_size(len(track_entry)) + track_entry

    clusters = bytearray()
    cur_cl: bytearray | None = None
    has_audio = False

    def flush_cluster() -> None:
        nonlocal cur_cl, has_audio
        if cur_cl is not None and has_audio:
            clusters.extend(b"\x1f\x43\xb6\x75")
            clusters.extend(_ebml_size(len(cur_cl)))
            clusters.extend(cur_cl)
        cur_cl = None
        has_audio = False

    p = Path(path)
    fsize = p.stat().st_size
    CHUNK = 8 * 1024 * 1024
    with p.open("rb") as fh:
        pos = first_cluster
        buf_start = -1
        buf = b""
        mv = memoryview(b"")

        def ensure(offset: int, need: int) -> int | None:
            nonlocal buf_start, buf, mv
            if offset >= fsize:
                return None
            if buf_start < 0 or offset < buf_start or offset + need > buf_start + len(buf):
                fh.seek(offset)
                buf = fh.read(max(need, CHUNK))
                mv = memoryview(buf)
                buf_start = offset
                if not buf:
                    return None
            return offset - buf_start

        while pos < fsize - 4:
            rel = ensure(pos, 16)
            if rel is None or rel + 4 > len(buf):
                break
            id_o = _read_vint(mv, rel, True)
            if not id_o:
                break
            sz_o = _read_vint(mv, rel + id_o[1], False)
            if not sz_o:
                break
            eid, idl, _ = id_o
            sz, szl, unk = sz_o
            ds = pos + idl + szl

            if eid == 0x1F43B675:
                flush_cluster()
                cur_cl = bytearray()
                pos = ds
                continue
            if unk:
                pos = ds
                continue

            if eid == 0xE7 and cur_cl is not None:
                rfull = ensure(pos, idl + szl + sz)
                if rfull is not None and rfull + idl + szl + sz <= len(buf):
                    cur_cl.extend(mv[rfull : rfull + idl + szl + sz])
            elif eid == 0xA3 and cur_cl is not None:
                r2 = ensure(ds, min(sz, 12))
                if r2 is not None:
                    tv = _read_vint(mv, r2, False)
                    if tv and tv[0] == track_num:
                        rfull = ensure(pos, idl + szl + sz)
                        if rfull is not None and rfull + idl + szl + sz <= len(buf):
                            cur_cl.extend(mv[rfull : rfull + idl + szl + sz])
                            has_audio = True
            elif eid == 0xA0 and cur_cl is not None:
                rfull = ensure(pos, idl + szl + sz)
                if rfull is not None and rfull + idl + szl + sz <= len(buf):
                    gp = rfull + idl + szl
                    gend = gp + sz
                    matched = False
                    while gp < gend:
                        gid = _read_vint(mv, gp, True)
                        gsz = _read_vint(mv, gp + gid[1], False) if gid else None
                        if not gid or not gsz:
                            break
                        gds = gp + gid[1] + gsz[1]
                        if gid[0] == 0xA1:
                            tv = _read_vint(mv, gds, False)
                            matched = bool(tv and tv[0] == track_num)
                            break
                        gp = gds + gsz[0]
                    if matched:
                        cur_cl.extend(mv[rfull : rfull + idl + szl + sz])
                        has_audio = True
            pos = ds + sz

    flush_cluster()
    seg_body = info_raw + tracks_el + bytes(clusters)
    return "audio/x-matroska", ebml_hdr + b"\x18\x53\x80\x67" + _ebml_size(len(seg_body)) + seg_body
