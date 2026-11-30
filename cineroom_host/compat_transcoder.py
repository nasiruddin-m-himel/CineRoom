"""Live on-demand H.264 + stereo AAC HLS transcoder for browser compatibility (e.g. 10-bit x265)."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

FFMPEG_ZIP_URLS = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
)
SEG_SEC = 6
_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def get_ffmpeg_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local_app) if local_app else Path.home()
    return base / "CineRoom" / "ffmpeg.exe"


def ensure_ffmpeg(on_status: Callable[[str], None] | None = None) -> Path:
    """Return path to ffmpeg.exe, downloading static Windows build once if missing."""
    on_path = shutil.which("ffmpeg")
    if on_path and os.path.isfile(on_path):
        return Path(on_path)

    dest = get_ffmpeg_path()
    if dest.is_file() and dest.stat().st_size > 10_000_000:
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    zip_tmp = dest.with_suffix(".zip.tmp")
    exe_tmp = dest.with_suffix(".exe.tmp")
    last_err: Exception | None = None

    for idx, url in enumerate(FFMPEG_ZIP_URLS):
        try:
            if on_status:
                on_status("Downloading FFmpeg compatibility engine (~85 MB, one-time)...")
            req = urllib.request.Request(url, headers={"User-Agent": "CineRoom-Host/1.0"})
            with urllib.request.urlopen(req, timeout=25) as resp, zip_tmp.open("wb") as out:
                got = 0
                while True:
                    chunk = resp.read(524288)
                    if not chunk:
                        break
                    out.write(chunk)
                    got += len(chunk)
                    if on_status and (got % (10 * 1024 * 1024) < 524288):
                        on_status(f"Downloading FFmpeg ({got // (1024 * 1024)} MB)...")
            with zipfile.ZipFile(zip_tmp, "r") as zf:
                member = next(
                    (n for n in zf.namelist() if n.lower().endswith("/bin/ffmpeg.exe") or n.lower() == "ffmpeg.exe"),
                    None,
                )
                if not member:
                    raise RuntimeError("bin/ffmpeg.exe not found inside FFmpeg archive")
                with zf.open(member) as src, exe_tmp.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            exe_tmp.replace(dest)
            return dest
        except Exception as exc:
            last_err = exc
        finally:
            zip_tmp.unlink(missing_ok=True)
            exe_tmp.unlink(missing_ok=True)

    raise RuntimeError(f"Failed to download ffmpeg.exe: {last_err}")


def probe_duration_sec(movie_path: Path, ffmpeg_exe: Path, mkv_tracks: dict[str, Any] | None = None) -> float:
    """Return movie duration in seconds using MKV Info Duration or ffmpeg stderr probe."""
    if mkv_tracks and float(mkv_tracks.get("durationSec") or 0) > 0:
        return float(mkv_tracks["durationSec"])
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            [str(ffmpeg_exe), "-hide_banner", "-i", str(movie_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=flags,
        )
        m = _DUR_RE.search(res.stderr or "")
        if m:
            hh, mm, ss = int(m.group(1)), int(m.group(2)), float(m.group(3))
            return hh * 3600 + mm * 60 + ss
    except Exception:
        pass
    return 7200.0


class CompatTranscoder:
    """On-demand H.264 + stereo AAC HLS segment producer with seek recovery."""

    def __init__(self, movie_path: Path, mkv_tracks: dict[str, Any] | None = None) -> None:
        self.movie_path = Path(movie_path)
        self.ffmpeg_exe = ensure_ffmpeg()
        self.duration_sec = max(float(SEG_SEC), probe_duration_sec(self.movie_path, self.ffmpeg_exe, mkv_tracks))
        self.total_segs = max(1, math.ceil(self.duration_sec / SEG_SEC))
        self._root_dir = Path(tempfile.mkdtemp(prefix="cineroom_hls_"))
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._active_audio = -1
        self._worker_start_seg = -1
        self._max_seen_seg = -1
        self._stopping = False

    def _dir_for_audio(self, audio_idx: int) -> Path:
        d = self._root_dir / f"a{audio_idx}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def build_playlist(self, audio_idx: int) -> str:
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            f"#EXT-X-TARGETDURATION:{SEG_SEC + 1}",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:VOD",
        ]
        rem = self.duration_sec
        for seg_idx in range(self.total_segs):
            dur = min(float(SEG_SEC), max(0.2, rem))
            rem -= SEG_SEC
            lines.append(f"#EXTINF:{dur:.3f},")
            lines.append(f"compat_seg/{audio_idx}/{seg_idx}.ts")
        lines.append("#EXT-X-ENDLIST")
        return "\n".join(lines) + "\n"

    def _kill_worker(self) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None

    def _spawn_worker(self, audio_idx: int, start_seg: int) -> None:
        self._kill_worker()
        seg_dir = self._dir_for_audio(audio_idx)
        start_sec = start_seg * SEG_SEC
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cmd = [
            str(self.ffmpeg_exe),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start_sec:.3f}",
            "-i",
            str(self.movie_path),
            "-map",
            "0:v:0",
            "-map",
            f"0:a:{audio_idx}?",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "23",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{SEG_SEC})",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-b:a",
            "192k",
            "-output_ts_offset",
            f"{start_sec:.3f}",
            "-f",
            "hls",
            "-hls_time",
            str(SEG_SEC),
            "-hls_list_size",
            "0",
            "-hls_segment_type",
            "mpegts",
            "-hls_flags",
            "temp_file",
            "-start_number",
            str(start_seg),
            "-hls_segment_filename",
            str(seg_dir / "seg_%d.ts"),
            str(seg_dir / "live.m3u8"),
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        self._active_audio = audio_idx
        self._worker_start_seg = start_seg
        self._max_seen_seg = start_seg

    def get_segment(self, audio_idx: int, seg_idx: int, timeout_sec: float = 25.0) -> bytes:
        if self._stopping or seg_idx < 0 or seg_idx >= self.total_segs:
            raise IndexError(f"Invalid segment {seg_idx}")

        seg_path = self._dir_for_audio(audio_idx) / f"seg_{seg_idx}.ts"
        if seg_path.is_file() and seg_path.stat().st_size > 0:
            return seg_path.read_bytes()

        with self._lock:
            if self._stopping:
                raise RuntimeError("Transcoder stopping")
            if seg_path.is_file() and seg_path.stat().st_size > 0:
                return seg_path.read_bytes()
            running = self._proc is not None and self._proc.poll() is None
            same_stream = (
                running
                and self._active_audio == audio_idx
                and self._worker_start_seg <= seg_idx <= self._max_seen_seg + 4
            )
            if not same_stream:
                self._spawn_worker(audio_idx, seg_idx)
            elif seg_idx > self._max_seen_seg:
                self._max_seen_seg = seg_idx

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline and not self._stopping:
            if seg_path.is_file() and seg_path.stat().st_size > 0:
                return seg_path.read_bytes()
            time.sleep(0.15)

        raise TimeoutError(f"Timed out waiting for HLS segment {seg_idx}")

    def stop(self) -> None:
        self._stopping = True
        with self._lock:
            self._kill_worker()
        shutil.rmtree(self._root_dir, ignore_errors=True)
