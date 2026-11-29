"""CineRoom Host — 1-Click Cloudflare Quick Tunnel Movie Streamer UI."""

from __future__ import annotations

import ctypes
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

from host_server import CloudflareTunnel, ThreadedRangeServer, ensure_cloudflared

_BG = "#0a0c13"
_CARD = "#131724"
_INPUT_BG = "#1f263d"
_BTN_BG = "#262f49"
_BTN_HOVER = "#344063"
_ACCENT = "#ff5e7e"
_VIOLET = "#8b5cf6"
_GREEN = "#2ed573"
_AMBER = "#f59e0b"
_TEXT = "#f1f5f9"
_MUTED = "#94a3b8"


def _fmt_size(b: int) -> str:
    if b < 1024 * 1024:
        return f"{b / 1024:.0f} KB"
    if b < 1024 * 1024 * 1024:
        return f"{b / (1024 * 1024):.1f} MB"
    return f"{b / (1024 * 1024 * 1024):.2f} GB"


def _fmt_speed(bps: float) -> str:
    if bps < 1024:
        return f"{bps:.0f} B/s"
    if bps < 1024 * 1024:
        return f"{bps / 1024:.0f} KB/s"
    return f"{bps / (1024 * 1024):.2f} MB/s"


class CineRoomHostApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("CineRoom Host — Direct Movie Streamer")
        self.root.geometry("520x470")
        self.root.minsize(480, 440)
        self.root.configure(bg=_BG)

        self.server = ThreadedRangeServer()
        self.tunnel = CloudflareTunnel()
        self.movie_path = ""
        self.sub_path = ""
        self.stream_url = ""
        self._busy = False
        self._running = False
        self._ui_q: queue.Queue[dict[str, Any]] = queue.Queue()

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(200, self._tick)

    def _btn(
        self,
        parent: tk.Widget,
        text: str,
        cmd: Any,
        *,
        bg: str = _BTN_BG,
        hover: str = _BTN_HOVER,
        fg: str = _TEXT,
        bold: bool = False,
        pady: int = 7,
    ) -> tk.Button:
        b = tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground="#64748b",
            relief="flat",
            bd=0,
            cursor="hand2",
            padx=12,
            pady=pady,
            font=("Segoe UI", 9, "bold" if bold else "normal"),
        )
        b.bind("<Enter>", lambda _e: b.configure(bg=hover) if str(b["state"]) != "disabled" else None)
        b.bind("<Leave>", lambda _e: b.configure(bg=bg))
        return b

    def _build_ui(self) -> None:
        wrap = tk.Frame(self.root, bg=_BG, padx=16, pady=14)
        wrap.pack(fill="both", expand=True)

        hdr = tk.Frame(wrap, bg=_BG)
        hdr.pack(fill="x", pady=(0, 12))
        tk.Label(hdr, text="📡 CineRoom Host", bg=_BG, fg=_TEXT, font=("Segoe UI", 16, "bold")).pack(side="left")
        self.lbl_pill = tk.Label(hdr, text="  ● Idle  ", bg=_BTN_BG, fg=_MUTED, font=("Segoe UI", 9, "bold"), padx=8, pady=4)
        self.lbl_pill.pack(side="right")

        # Card 1: Pick Movie
        c1 = tk.Frame(wrap, bg=_CARD, padx=14, pady=12)
        c1.pack(fill="x", pady=(0, 10))
        tk.Label(c1, text="1. PICK YOUR LOCAL MOVIE FILE", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 8))

        row1 = tk.Frame(c1, bg=_CARD)
        row1.pack(fill="x", pady=(0, 6))
        self.btn_pick = self._btn(row1, "📂 Pick Movie File", self._pick_movie, bg=_ACCENT, hover="#ff456b", fg="#fff", bold=True)
        self.btn_pick.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_sub = self._btn(row1, "💬 +Subtitle (Optional)", self._pick_sub)
        self.btn_sub.pack(side="left")

        self.lbl_movie = tk.Label(c1, text="No movie selected yet", bg=_CARD, fg=_MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_movie.pack(fill="x")
        self.lbl_sub = tk.Label(c1, text="", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8), anchor="w")
        self.lbl_sub.pack(fill="x")

        # Card 2: Tunnel Control & Stream URL
        c2 = tk.Frame(wrap, bg=_CARD, padx=14, pady=12)
        c2.pack(fill="x", pady=(0, 10))
        tk.Label(c2, text="2. START FREE CLOUDFLARE STREAM TUNNEL", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 8))

        self.btn_toggle = self._btn(c2, "🚀 Start Stream Tunnel", self._toggle_tunnel, bg=_VIOLET, hover="#7c3aed", fg="#fff", bold=True, pady=9)
        self.btn_toggle.pack(fill="x", pady=(0, 10))

        tk.Label(c2, text="Stream URL (paste this in CineRoom → 🌐 Stream URL):", bg=_CARD, fg=_TEXT, font=("Segoe UI", 9), anchor="w").pack(fill="x")
        url_row = tk.Frame(c2, bg=_CARD)
        url_row.pack(fill="x", pady=(4, 6))
        self.var_url = tk.StringVar()
        self.entry_url = tk.Entry(url_row, textvariable=self.var_url, state="readonly", readonlybackground=_INPUT_BG, fg=_TEXT, relief="flat", font=("Segoe UI", 9))
        self.entry_url.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 6))
        self.btn_copy = self._btn(url_row, "📋 Copy", self._copy_url)
        self.btn_copy.pack(side="right")

        self.lbl_stats = tk.Label(c2, text="Zero signup, unlimited bandwidth, original movie quality.", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8.5), anchor="w")
        self.lbl_stats.pack(fill="x")

        tk.Label(
            wrap,
            text="Keep this window open while watching. Closing it stops the stream immediately.",
            bg=_BG,
            fg=_MUTED,
            font=("Segoe UI", 8.5),
            justify="center",
        ).pack(pady=(6, 0))

    def _pick_movie(self) -> None:
        if self._running or self._busy:
            messagebox.showinfo("CineRoom Host", "Stop the current tunnel before changing movies.")
            return
        init_dir = str(Path.home() / "Videos")
        p = filedialog.askopenfilename(
            title="Select movie file to host",
            initialdir=init_dir if os.path.isdir(init_dir) else str(Path.home()),
            filetypes=[("Video Files", "*.mp4 *.mkv *.webm *.mov *.m4v *.avi"), ("All Files", "*.*")],
        )
        if p and os.path.isfile(p):
            self.movie_path = p
            sz = _fmt_size(Path(p).stat().st_size)
            self.lbl_movie.configure(text=f"🎬 {Path(p).name} ({sz})", fg=_TEXT)

    def _pick_sub(self) -> None:
        if self._running or self._busy:
            return
        p = filedialog.askopenfilename(title="Select subtitle", filetypes=[("Subtitles", "*.srt *.vtt"), ("All Files", "*.*")])
        if p and os.path.isfile(p):
            self.sub_path = p
            self.lbl_sub.configure(text=f"💬 Subtitle: {Path(p).name}", fg=_GREEN)

    def _copy_url(self) -> None:
        u = self.var_url.get().strip()
        if not u:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(u)
        self.lbl_stats.configure(text="📋 Stream URL copied! Paste it into CineRoom → 🌐 Stream URL.", fg=_GREEN)

    def _toggle_tunnel(self) -> None:
        if self._busy:
            return
        if self._running:
            self._stop_tunnel()
            return
        if not self.movie_path:
            messagebox.showwarning("CineRoom Host", "Pick a movie file first!")
            return

        self._busy = True
        self.btn_toggle.configure(text="Starting Cloudflare Tunnel...", state="disabled")
        self.lbl_pill.configure(text="  ● Starting...  ", fg=_AMBER)
        movie, sub = self.movie_path, (self.sub_path or None)

        def _worker() -> None:
            try:
                cf_exe = ensure_cloudflared(lambda msg: self._ui_q.put({"kind": "status", "text": msg}))
                self._ui_q.put({"kind": "status", "text": "Starting local HTTP byte-range server..."})
                port = self.server.start(movie, sub)
                self._ui_q.put({"kind": "status", "text": "Opening Cloudflare Quick Tunnel..."})
                base_url = self.tunnel.start(cf_exe, port)
                full_url = self.server.build_stream_url(base_url)
                self._ui_q.put({"kind": "started", "url": full_url})
            except Exception as exc:
                self.tunnel.stop()
                self.server.stop()
                self._ui_q.put({"kind": "error", "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()

    def _stop_tunnel(self) -> None:
        self.tunnel.stop()
        self.server.stop()
        self._running = False
        self._busy = False
        self.var_url.set("")
        self.btn_toggle.configure(text="🚀 Start Stream Tunnel", state="normal")
        self.lbl_pill.configure(text="  ● Idle  ", fg=_MUTED)
        self.lbl_stats.configure(text="Tunnel stopped.", fg=_MUTED)

    def _tick(self) -> None:
        while True:
            try:
                evt = self._ui_q.get_nowait()
            except queue.Empty:
                break
            kind = evt.get("kind")
            if kind == "status":
                self.lbl_stats.configure(text=str(evt.get("text", "")), fg=_AMBER)
            elif kind == "started":
                self._busy = False
                self._running = True
                url = str(evt.get("url", ""))
                self.var_url.set(url)
                self.root.clipboard_clear()
                self.root.clipboard_append(url)
                self.btn_toggle.configure(text="⏹ Stop Tunnel", state="normal")
                self.lbl_pill.configure(text="  ● Live  ", fg=_GREEN)
                self.lbl_stats.configure(text="✅ Live & copied! Paste into CineRoom → 🌐 Stream URL.", fg=_GREEN)
            elif kind == "error":
                self._stop_tunnel()
                messagebox.showerror("CineRoom Host", f"Failed to start tunnel:\n{evt.get('error', '')}")

        if self._running:
            total_b, bps = self.server.get_stats()
            self.lbl_pill.configure(text=f"  ● Live • ↑ {_fmt_speed(bps)}  ", fg=_GREEN)
            if total_b > 0:
                self.lbl_stats.configure(text=f"Streaming original file • ↑ {_fmt_speed(bps)} • {_fmt_size(total_b)} sent", fg=_TEXT)

        self.root.after(400, self._tick)

    def _on_close(self) -> None:
        self.tunnel.stop()
        self.server.stop()
        self.root.destroy()


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    CineRoomHostApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
