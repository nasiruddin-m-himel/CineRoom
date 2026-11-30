"""Local threaded HTTP 206 byte-range server and Cloudflare Quick Tunnel runner."""

from __future__ import annotations

import gzip
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, unquote

from compat_transcoder import CompatTranscoder
from mkv_parser import extract_mkv_audio_track, extract_mkv_subtitle_track, inspect_mkv_tracks

CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
_CHUNK_SIZE = 262144  # 256 KB
_TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)


def get_cloudflared_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local_app) if local_app else Path.home()
    return base / "CineRoom" / "cloudflared.exe"


def ensure_cloudflared(on_status: Callable[[str], None] | None = None) -> Path:
    """Return path to cloudflared.exe, downloading the official binary if missing."""
    on_path = shutil.which("cloudflared")
    if on_path and os.path.isfile(on_path):
        return Path(on_path)

    dest = get_cloudflared_path()
    if dest.is_file() and dest.stat().st_size > 1_000_000:
        return dest

    if on_status:
        on_status("Downloading Cloudflare Tunnel (~55 MB, one-time)...")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".exe.tmp")
    req = urllib.request.Request(CLOUDFLARED_URL, headers={"User-Agent": "CineRoom-Host/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        while True:
            buf = resp.read(262144)
            if not buf:
                break
            out.write(buf)
    tmp.replace(dest)
    return dest


def guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".mp4" or ext == ".m4v":
        return "video/mp4"
    if ext == ".mkv":
        return "video/x-matroska"
    if ext == ".webm":
        return "video/webm"
    if ext == ".mov":
        return "video/quicktime"
    return "application/octet-stream"


def srt_to_vtt(raw: str) -> str:
    clean = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    return "WEBVTT\n\n" + re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", clean)


class _RangeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(server_address, handler)
        self.token: str = ""
        self.movie_path: Path | None = None
        self.movie_size: int = 0
        self.movie_mime: str = "video/mp4"
        self.vtt_bytes: bytes | None = None
        self.mkv_tracks: dict[str, Any] | None = None
        self._mkv_sub_cache: dict[int, tuple[str, bytes]] = {}
        self._mkv_audio_cache: dict[int, tuple[str, bytes]] = {}
        self._mkv_lock = threading.Lock()
        self.compat: CompatTranscoder | None = None
        self._compat_lock = threading.Lock()
        self.stopping = False
        self._stats_lock = threading.Lock()
        self._bytes_sent = 0
        self._window: deque[tuple[float, int]] = deque()

    def get_compat(self) -> CompatTranscoder:
        with self._compat_lock:
            if self.compat is None:
                if self.movie_path is None or not self.movie_path.is_file():
                    raise FileNotFoundError("Movie file missing")
                self.compat = CompatTranscoder(self.movie_path, self.mkv_tracks)
            return self.compat

    def record_bytes(self, n: int) -> None:
        now = time.monotonic()
        with self._stats_lock:
            self._bytes_sent += n
            self._window.append((now, n))
            while self._window and now - self._window[0][0] > 3.0:
                self._window.popleft()

    def get_stats(self) -> tuple[int, float]:
        now = time.monotonic()
        with self._stats_lock:
            while self._window and now - self._window[0][0] > 3.0:
                self._window.popleft()
            if not self._window:
                return self._bytes_sent, 0.0
            total_win = sum(b for _, b in self._window)
            span = max(0.5, now - self._window[0][0])
            return self._bytes_sent, total_win / span


class _StreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range")
        self.send_header("Access-Control-Expose-Headers", "Content-Range, Content-Length, Accept-Ranges")

    def _send_empty(self, code: int) -> None:
        self.send_response(code)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _prepare_range(self, size: int, mime: str) -> tuple[int, int, bool] | None:
        range_hdr = self.headers.get("Range")
        start, end, is_partial = 0, size - 1, False
        if range_hdr:
            m = re.match(r"bytes=(\d+)-(\d*)", range_hdr.strip(), re.IGNORECASE)
            if m:
                is_partial = True
                start = int(m.group(1))
                if m.group(2):
                    end = min(size - 1, int(m.group(2)))
                if start < 0 or start >= size or end < start:
                    self.send_response(416)
                    self._send_cors_headers()
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
        length = end - start + 1
        self.send_response(206 if is_partial else 200)
        self._send_cors_headers()
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if is_partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        return start, length, is_partial

    def _send_json(self, code: int, obj: Any, send_body: bool) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if send_body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:  # noqa: N802
        self._serve(send_body=False)

    def do_GET(self) -> None:  # noqa: N802
        self._serve(send_body=True)

    def _serve(self, send_body: bool) -> None:
        srv: _RangeHTTPServer = self.server  # type: ignore[assignment]
        clean_path = unquote(self.path.split("?", 1)[0])
        parts = [p for p in clean_path.split("/") if p]
        if len(parts) < 2 or parts[0] != srv.token:
            self.send_response(404)
            self._send_cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if parts[1] == "mkv_tracks.json":
            if srv.mkv_tracks is None:
                self._send_json(200, {"audioTracks": [], "subTracks": []}, send_body)
                return
            payload = {
                "timestampScale": srv.mkv_tracks["timestampScale"],
                "audioTracks": srv.mkv_tracks["audioTracks"],
                "subTracks": srv.mkv_tracks["subTracks"],
            }
            self._send_json(200, payload, send_body)
            return

        if len(parts) >= 3 and parts[1] == "mkv_sub":
            if srv.movie_path is None or not srv.movie_path.is_file():
                self.send_response(404)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            m = re.match(r"^(\d+)", parts[2])
            if not m:
                self.send_response(400)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            track_num = int(m.group(1))
            try:
                with srv._mkv_lock:
                    cached = srv._mkv_sub_cache.get(track_num)
                    if cached is None:
                        cached = extract_mkv_subtitle_track(srv.movie_path, track_num)
                        srv._mkv_sub_cache[track_num] = cached
                ctype, raw_bytes = cached
            except Exception:
                self.send_response(404)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            use_gzip = "gzip" in (self.headers.get("Accept-Encoding") or "").lower() and len(raw_bytes) > 4096
            body = gzip.compress(raw_bytes, compresslevel=1) if use_gzip else raw_bytes
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", ctype)
            if use_gzip:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if send_body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            return

        if len(parts) >= 3 and parts[1] == "mkv_audio":
            if srv.movie_path is None or not srv.movie_path.is_file():
                self._send_empty(404)
                return
            m = re.match(r"^(\d+)", parts[2])
            if not m:
                self._send_empty(400)
                return
            track_num = int(m.group(1))
            try:
                with srv._mkv_lock:
                    cached = srv._mkv_audio_cache.get(track_num)
                    if cached is None:
                        cached = extract_mkv_audio_track(srv.movie_path, track_num)
                        srv._mkv_audio_cache[track_num] = cached
                ctype, raw_bytes = cached
            except Exception:
                self._send_empty(404)
                return
            rng = self._prepare_range(len(raw_bytes), ctype)
            if rng is None or not send_body:
                return
            start, length, _ = rng
            try:
                mv = memoryview(raw_bytes)[start : start + length]
                for off in range(0, length, _CHUNK_SIZE):
                    if srv.stopping:
                        break
                    piece = mv[off : off + _CHUNK_SIZE]
                    self.wfile.write(piece)
                    srv.record_bytes(len(piece))
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            return

        if parts[1] == "compat.m3u8":
            try:
                q = self.path.split("?", 1)[1] if "?" in self.path else ""
                a_idx = max(0, int(parse_qs(q).get("a", ["0"])[0]))
                m3u8 = srv.get_compat().build_playlist(a_idx).encode("utf-8")
            except Exception:
                self._send_empty(500)
                return
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/vnd.apple.mpegurl; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(m3u8)))
            self.end_headers()
            if send_body:
                try:
                    self.wfile.write(m3u8)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            return

        if len(parts) >= 4 and parts[1] == "compat_seg":
            try:
                a_idx = max(0, int(parts[2]))
                m_seg = re.match(r"^(\d+)", parts[3])
                if not m_seg:
                    self._send_empty(400)
                    return
                seg_idx = int(m_seg.group(1))
                seg_bytes = srv.get_compat().get_segment(a_idx, seg_idx)
            except Exception:
                self._send_empty(500)
                return
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Cache-Control", "max-age=60")
            self.send_header("Content-Length", str(len(seg_bytes)))
            self.end_headers()
            if send_body:
                try:
                    self.wfile.write(seg_bytes)
                    srv.record_bytes(len(seg_bytes))
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            return

        if parts[1] == "sub.vtt":
            if not srv.vtt_bytes:
                self.send_response(404)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "text/vtt; charset=utf-8")
            self.send_header("Content-Length", str(len(srv.vtt_bytes)))
            self.end_headers()
            if send_body:
                try:
                    self.wfile.write(srv.vtt_bytes)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
            return

        if srv.movie_path is None or not srv.movie_path.is_file():
            self._send_empty(404)
            return

        rng = self._prepare_range(srv.movie_size, srv.movie_mime)
        if rng is None or not send_body:
            return
        start, length, _ = rng

        try:
            with srv.movie_path.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0 and not srv.stopping:
                    chunk = fh.read(min(_CHUNK_SIZE, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    srv.record_bytes(len(chunk))
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass


class ThreadedRangeServer:
    """Manages the local loopback HTTP 206 server."""

    def __init__(self) -> None:
        self._srv: _RangeHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self._srv.server_address[1]) if self._srv else 0

    @property
    def token(self) -> str:
        return self._srv.token if self._srv else ""

    @property
    def filename(self) -> str:
        return self._srv.movie_path.name if self._srv and self._srv.movie_path else ""

    def start(self, movie_path: str | Path, subtitle_path: str | Path | None = None) -> int:
        self.stop()
        mp = Path(movie_path)
        if not mp.is_file():
            raise FileNotFoundError(f"Movie file not found: {mp}")

        srv = _RangeHTTPServer(("127.0.0.1", 0), _StreamHandler)
        srv.token = secrets.token_urlsafe(12)
        srv.movie_path = mp
        srv.movie_size = mp.stat().st_size
        srv.movie_mime = guess_mime(mp)
        if mp.suffix.lower() == ".mkv":
            try:
                srv.mkv_tracks = inspect_mkv_tracks(mp)
            except Exception:
                srv.mkv_tracks = None
        if subtitle_path:
            sp = Path(subtitle_path)
            if sp.is_file():
                raw = sp.read_text(encoding="utf-8", errors="replace")
                vtt = raw if sp.suffix.lower() == ".vtt" else srt_to_vtt(raw)
                srv.vtt_bytes = vtt.encode("utf-8")

        self._srv = srv
        self._thread = threading.Thread(target=srv.serve_forever, name="cineroom-range-http", daemon=True)
        self._thread.start()
        return int(srv.server_address[1])

    def build_stream_url(self, base_url: str) -> str:
        base = base_url.rstrip("/")
        return f"{base}/{self.token}/{quote(self.filename)}"

    def get_stats(self) -> tuple[int, float]:
        return self._srv.get_stats() if self._srv else (0, 0.0)

    def stop(self) -> None:
        if self._srv is not None:
            self._srv.stopping = True
            if self._srv.compat is not None:
                try:
                    self._srv.compat.stop()
                except Exception:
                    pass
            try:
                self._srv.shutdown()
            except Exception:
                pass
            try:
                self._srv.server_close()
            except Exception:
                pass
            self._srv = None
        self._thread = None


class CloudflareTunnel:
    """Runs a free unauthenticated Cloudflare Quick Tunnel pointing at localhost."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self.public_url: str = ""

    def start(self, cf_exe: Path, port: int, timeout_sec: float = 25.0) -> str:
        self.stop()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [str(cf_exe), "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        self._proc = proc
        found_evt = threading.Event()
        lines: list[str] = []

        def _reader() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.append(line.strip())
                m = _TUNNEL_URL_RE.search(line)
                if m and not self.public_url:
                    self.public_url = m.group(0)
                    found_evt.set()

        threading.Thread(target=_reader, name="cineroom-cf-log", daemon=True).start()
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if found_evt.is_set():
                # Poll Cloudflare DoH until the new trycloudflare subdomain resolves
                # (avoids poisoning Windows local DNS cache with an early NXDOMAIN)
                host = self.public_url.replace("https://", "").split("/", 1)[0]
                doh_url = f"https://cloudflare-dns.com/dns-query?name={host}&type=A"
                dns_deadline = time.monotonic() + 15.0
                while time.monotonic() < dns_deadline:
                    try:
                        import json
                        req = urllib.request.Request(doh_url, headers={"Accept": "application/dns-json"})
                        with urllib.request.urlopen(req, timeout=3) as r:
                            ans = json.loads(r.read().decode("utf-8")).get("Answer")
                            if ans:
                                break
                    except Exception:
                        pass
                    time.sleep(0.6)
                time.sleep(0.5)
                return self.public_url
            if proc.poll() is not None:
                break
            time.sleep(0.15)

        self.stop()
        tail = " | ".join(lines[-4:]) if lines else "no output"
        raise RuntimeError(f"Cloudflare tunnel did not start within {int(timeout_sec)}s ({tail}).")

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None
        self.public_url = ""
