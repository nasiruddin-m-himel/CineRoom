"""Tkinter desktop UI for CineRoom VLC Companion (multi-user compatible with CineRoom.html)."""

from __future__ import annotations

import os
import queue
import secrets
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from cineroom import APP_NAME, APP_VERSION
from cineroom.config import load_config, save_config
from cineroom.sync_engine import SyncEngine, SyncSnapshot
from cineroom.transport import SyncTransport
from cineroom.vlc_client import VlcClient, find_vlc_executable

_BG = "#0a0c13"
_CARD = "#131724"
_CARD_INNER = "#1a2033"
_INPUT_BG = "#1f263d"
_BTN_BG = "#262f49"
_BTN_HOVER = "#344063"
_ACCENT = "#ff5e7e"
_ACCENT_HOVER = "#ff456b"
_VIOLET = "#8b5cf6"
_GREEN = "#2ed573"
_AMBER = "#f59e0b"
_TEXT = "#f1f5f9"
_MUTED = "#94a3b8"

_ROOM_WORDS = (
    "amber", "aurora", "berry", "breeze", "candle", "cherry", "cinema", "cloud",
    "clover", "cocoa", "comet", "coral", "cozy", "dream", "ember", "honey",
    "indigo", "jasmine", "lantern", "lilac", "lunar", "maple", "meadow", "mocha",
    "moon", "nebula", "peach", "pearl", "popcorn", "rain", "rose", "ruby",
    "sky", "spark", "star", "sunset", "velvet", "violet", "willow",
)


def format_hms(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def generate_room_code() -> str:
    return f"{secrets.choice(_ROOM_WORDS)}-{secrets.choice(_ROOM_WORDS)}-{secrets.choice(_ROOM_WORDS)}-{secrets.randbelow(9000)+1000}"


class CineRoomVlcApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} — Multi-User Watch Party")
        self.root.geometry("560x820")
        self.root.minsize(500, 720)
        self.root.configure(bg=_BG)

        self.cfg = load_config()
        self.vlc = VlcClient()
        self.ui_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self.transport: SyncTransport | None = None
        self.engine: SyncEngine | None = None
        self._connecting = False
        self._code_visible = False
        self._loaded_movie_name = ""
        self._audio_sig: tuple[tuple[int, str], ...] = ()
        self._sub_sig: tuple[tuple[int, str], ...] = ()

        self._setup_styles()
        self._build_ui()
        self._load_initial_values()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(150, self._tick)

    def _setup_styles(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Cine.TCombobox",
            fieldbackground=_INPUT_BG,
            background=_BTN_BG,
            foreground=_TEXT,
            arrowcolor=_TEXT,
            borderwidth=0,
        )
        style.map(
            "Cine.TCombobox",
            fieldbackground=[("readonly", _INPUT_BG)],
            foreground=[("readonly", _TEXT)],
        )

    def _make_btn(
        self,
        parent: tk.Widget,
        text: str,
        command: Any,
        *,
        bg: str = _BTN_BG,
        hover: str = _BTN_HOVER,
        fg: str = _TEXT,
        padx: int = 10,
        pady: int = 6,
        font_size: int = 9,
        bold: bool = False,
    ) -> tk.Button:
        weight = "bold" if bold else "normal"
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground="#64748b",
            relief="flat",
            bd=0,
            cursor="hand2",
            padx=padx,
            pady=pady,
            font=("Segoe UI", font_size, weight),
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover) if str(btn["state"]) != "disabled" else None)
        btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
        return btn

    def _make_card(self, parent: tk.Widget, title: str) -> tk.Frame:
        outer = tk.Frame(parent, bg=_CARD, padx=14, pady=11)
        outer.pack(fill="x", pady=(0, 9))
        tk.Label(outer, text=title, bg=_CARD, fg=_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 6))
        return outer

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=_BG, padx=15, pady=12)
        container.pack(fill="both", expand=True)

        # Header
        header = tk.Frame(container, bg=_BG)
        header.pack(fill="x", pady=(0, 10))
        tk.Label(header, text=f"🎬 {APP_NAME}", bg=_BG, fg=_TEXT, font=("Segoe UI", 16, "bold")).pack(side="left")
        tk.Label(header, text=f" v{APP_VERSION}", bg=_BG, fg=_MUTED, font=("Segoe UI", 9)).pack(side="left", pady=(5, 0))
        self.pill_label = tk.Label(header, text="  ● Offline  ", bg=_BTN_BG, fg=_MUTED, font=("Segoe UI", 9, "bold"), padx=8, pady=4)
        self.pill_label.pack(side="right")

        # Card 1: Room
        room_card = self._make_card(container, "PRIVATE WATCH PARTY (COMPATIBLE WITH CINEROOM.HTML)")
        row1 = tk.Frame(room_card, bg=_CARD)
        row1.pack(fill="x", pady=(0, 6))

        name_col = tk.Frame(row1, bg=_CARD)
        name_col.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(name_col, text="Your Name", bg=_CARD, fg=_TEXT, font=("Segoe UI", 9)).pack(anchor="w")
        self.var_name = tk.StringVar()
        self.entry_name = tk.Entry(name_col, textvariable=self.var_name, bg=_INPUT_BG, fg=_TEXT, insertbackground=_TEXT, relief="flat", font=("Segoe UI", 10))
        self.entry_name.pack(fill="x", ipady=4, pady=(2, 0))

        srv_col = tk.Frame(row1, bg=_CARD)
        srv_col.pack(side="right")
        tk.Label(srv_col, text="Relay Server", bg=_CARD, fg=_TEXT, font=("Segoe UI", 9)).pack(anchor="w")
        self.var_broker = tk.StringVar(value="Auto")
        self.combo_broker = ttk.Combobox(srv_col, textvariable=self.var_broker, values=("Auto", "EMQX", "HiveMQ"), state="readonly", width=10, style="Cine.TCombobox", font=("Segoe UI", 9))
        self.combo_broker.pack(ipady=2, pady=(2, 0))

        tk.Label(room_card, text="Secret Room Code (same code works on Android & Windows)", bg=_CARD, fg=_TEXT, font=("Segoe UI", 9)).pack(anchor="w")
        row2 = tk.Frame(room_card, bg=_CARD)
        row2.pack(fill="x", pady=(2, 8))
        self.var_code = tk.StringVar()
        self.entry_code = tk.Entry(row2, textvariable=self.var_code, show="•", bg=_INPUT_BG, fg=_TEXT, insertbackground=_TEXT, relief="flat", font=("Segoe UI", 10))
        self.entry_code.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 5))
        self.btn_toggle_code = self._make_btn(row2, "Show", self._toggle_code_visibility, padx=8, pady=4)
        self.btn_toggle_code.pack(side="left", padx=(0, 4))
        self.btn_new_code = self._make_btn(row2, "New", self._generate_new_code, padx=8, pady=4)
        self.btn_new_code.pack(side="left", padx=(0, 4))
        self.btn_copy_code = self._make_btn(row2, "Copy", self._copy_code, padx=8, pady=4)
        self.btn_copy_code.pack(side="left")

        self.btn_connect = self._make_btn(room_card, "Connect to Private Room", self._toggle_connect, bg=_ACCENT, hover=_ACCENT_HOVER, fg="#fff", bold=True, pady=7, font_size=10)
        self.btn_connect.pack(fill="x")

        # Card 2: VLC & Sync
        vlc_card = self._make_card(container, "VLC PLAYER & PARTY CONTROLS")
        vlc_row1 = tk.Frame(vlc_card, bg=_CARD)
        vlc_row1.pack(fill="x", pady=(0, 6))
        self.btn_pick_movie = self._make_btn(vlc_row1, "Pick Movie & Open VLC", self._pick_and_open_movie, bg=_ACCENT, hover=_ACCENT_HOVER, fg="#fff", bold=True, pady=6, font_size=9)
        self.btn_pick_movie.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.btn_subtitle = self._make_btn(vlc_row1, "+ Sub", self._pick_subtitle, pady=6)
        self.btn_subtitle.pack(side="left", padx=(0, 5))
        self.btn_subtitle.configure(state="disabled")
        self._make_btn(vlc_row1, "VLC Path", self._pick_vlc_exe, pady=6).pack(side="left")

        self.lbl_movie_info = tk.Label(vlc_card, text="No movie loaded yet", bg=_CARD, fg=_MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_movie_info.pack(fill="x")
        self.lbl_duration_warn = tk.Label(vlc_card, text="", bg=_CARD, fg=_AMBER, font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_duration_warn.pack(fill="x")

        tracks_row = tk.Frame(vlc_card, bg=_CARD)
        tracks_row.pack(fill="x", pady=(4, 4))
        tk.Label(tracks_row, text="🔊 Audio", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        self.var_audio = tk.StringVar(value="Default")
        self.combo_audio = ttk.Combobox(tracks_row, textvariable=self.var_audio, values=("Default",), state="readonly", width=16, style="Cine.TCombobox", font=("Segoe UI", 8))
        self.combo_audio.pack(side="left", padx=(0, 8))
        self.combo_audio.bind("<<ComboboxSelected>>", self._on_audio_selected)

        tk.Label(tracks_row, text="💬 Subs", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
        self.var_sub = tk.StringVar(value="Off")
        self.combo_sub = ttk.Combobox(tracks_row, textvariable=self.var_sub, values=("Off",), state="readonly", width=16, style="Cine.TCombobox", font=("Segoe UI", 8))
        self.combo_sub.pack(side="left", padx=(0, 6))
        self.combo_sub.bind("<<ComboboxSelected>>", self._on_sub_selected)

        self.var_sync_tracks = tk.BooleanVar(value=True)
        tk.Checkbutton(
            tracks_row,
            text="Sync",
            variable=self.var_sync_tracks,
            command=self._on_sync_tracks_toggle,
            bg=_CARD,
            fg=_MUTED,
            selectcolor=_INPUT_BG,
            activebackground=_CARD,
            activeforeground=_TEXT,
            font=("Segoe UI", 8),
        ).pack(side="right")

        ctrl_row = tk.Frame(vlc_card, bg=_CARD)
        ctrl_row.pack(fill="x", pady=(4, 6))
        self._make_btn(ctrl_row, "⏯ Play / Pause", self._on_play_pause, bold=True, pady=6).pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._make_btn(ctrl_row, "⏱ 3-2-1 Start", self._on_countdown, bg=_VIOLET, hover="#7c3aed", fg="#fff", bold=True, pady=6).pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_ready = self._make_btn(ctrl_row, "✓ Ready", self._on_ready, pady=6)
        self.btn_ready.pack(side="left", padx=(0, 4))
        self._make_btn(ctrl_row, "🔄 Sync", self._on_sync_now, pady=6).pack(side="left")

        offset_row = tk.Frame(vlc_card, bg=_CARD)
        offset_row.pack(fill="x")
        for lbl, d in (("-1s", -1.0), ("-0.5s", -0.5)):
            self._make_btn(offset_row, lbl, lambda delta=d: self._adjust_offset(delta), padx=7, pady=3, font_size=8).pack(side="left", padx=(0, 3))
        self.lbl_offset = tk.Label(offset_row, text="Offset: 0.0s", bg=_CARD, fg=_TEXT, font=("Segoe UI", 9, "bold"), padx=6)
        self.lbl_offset.pack(side="left", expand=True)
        for lbl, d in (("+0.5s", 0.5), ("+1s", 1.0)):
            self._make_btn(offset_row, lbl, lambda delta=d: self._adjust_offset(delta), padx=7, pady=3, font_size=8).pack(side="left", padx=(0, 3))
        self._make_btn(offset_row, "Reset", self._reset_offset, padx=7, pady=3, font_size=8).pack(side="left")

        # Card 3: People in Room
        people_card = self._make_card(container, "PEOPLE IN ROOM")
        self.lbl_people = tk.Label(
            people_card,
            text="You (VLC) • No movie",
            bg=_CARD_INNER,
            fg=_TEXT,
            font=("Segoe UI", 9),
            justify="left",
            anchor="w",
            padx=10,
            pady=7,
        )
        self.lbl_people.pack(fill="x")

        # Card 4: Reactions & Chat
        chat_card = tk.Frame(container, bg=_CARD, padx=14, pady=11)
        chat_card.pack(fill="both", expand=True)
        tk.Label(chat_card, text="REACTIONS & PRIVATE CHAT", bg=_CARD, fg=_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(0, 6))

        react_row = tk.Frame(chat_card, bg=_CARD)
        react_row.pack(fill="x", pady=(0, 6))
        for em in ("❤️", "😂", "😮", "😭", "🔥", "🍿", "👏", "⏸️"):
            self._make_btn(react_row, em, lambda e=em: self._send_reaction(e), padx=7, pady=3, font_size=9).pack(side="left", padx=(0, 4))

        log_frame = tk.Frame(chat_card, bg=_CARD_INNER)
        log_frame.pack(fill="both", expand=True, pady=(0, 6))
        sb = tk.Scrollbar(log_frame)
        sb.pack(side="right", fill="y")
        self.txt_chat = tk.Text(log_frame, height=6, bg=_CARD_INNER, fg=_TEXT, relief="flat", wrap="word", state="disabled", font=("Segoe UI", 9), yscrollcommand=sb.set, padx=8, pady=6)
        self.txt_chat.pack(side="left", fill="both", expand=True)
        sb.configure(command=self.txt_chat.yview)
        self.txt_chat.tag_configure("time", foreground="#64748b")
        self.txt_chat.tag_configure("system", foreground=_MUTED)
        self.txt_chat.tag_configure("you", foreground=_ACCENT)
        self.txt_chat.tag_configure("partner", foreground=_GREEN)
        self.txt_chat.tag_configure("reaction", foreground=_AMBER)

        send_row = tk.Frame(chat_card, bg=_CARD)
        send_row.pack(fill="x")
        self.var_chat = tk.StringVar()
        self.entry_chat = tk.Entry(send_row, textvariable=self.var_chat, bg=_INPUT_BG, fg=_TEXT, insertbackground=_TEXT, relief="flat", font=("Segoe UI", 10))
        self.entry_chat.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.entry_chat.bind("<Return>", lambda _e: self._send_chat())
        self._make_btn(send_row, "Send", self._send_chat, bg=_ACCENT, hover=_ACCENT_HOVER, fg="#fff", padx=14, pady=4).pack(side="right")

    def _load_initial_values(self) -> None:
        self.var_name.set(self.cfg.get("display_name") or "")
        self.var_code.set(self.cfg.get("room_code") or generate_room_code())
        mode_map = {"auto": "Auto", "emqx": "EMQX", "hivemq": "HiveMQ"}
        self.var_broker.set(mode_map.get(self.cfg.get("broker_mode", "auto"), "Auto"))
        vlc_exe = find_vlc_executable(self.cfg.get("vlc_path", ""))
        if vlc_exe:
            self.cfg["vlc_path"] = vlc_exe
            self._append_log("system", f"Found VLC: {vlc_exe}")
        else:
            self._append_log("system", "VLC not found automatically. Click 'VLC Path' to locate vlc.exe.")

    def _save_current_config(self) -> None:
        rev_map = {"Auto": "auto", "EMQX": "emqx", "HiveMQ": "hivemq"}
        self.cfg["display_name"] = self.var_name.get().strip()
        self.cfg["room_code"] = self.var_code.get().strip()
        self.cfg["broker_mode"] = rev_map.get(self.var_broker.get(), "auto")
        save_config(self.cfg)

    def _toggle_code_visibility(self) -> None:
        self._code_visible = not self._code_visible
        self.entry_code.configure(show="" if self._code_visible else "•")
        self.btn_toggle_code.configure(text="Hide" if self._code_visible else "Show")

    def _generate_new_code(self) -> None:
        if self.transport is not None and self.transport.connected:
            messagebox.showinfo(APP_NAME, "Disconnect first before generating a new code.")
            return
        self.var_code.set(generate_room_code())
        self._save_current_config()

    def _copy_code(self) -> None:
        code = self.var_code.get().strip()
        if code:
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            self._append_log("system", "Room code copied to clipboard.")

    def _toggle_connect(self) -> None:
        if self._connecting:
            return
        if self.transport is not None and self.transport.connected:
            self._disconnect()
            return
        name = self.var_name.get().strip() or "Me"
        code = self.var_code.get().strip()
        if not code:
            messagebox.showwarning(APP_NAME, "Enter or generate a Secret Room Code first.")
            return
        self._save_current_config()
        rev_map = {"Auto": "auto", "EMQX": "emqx", "HiveMQ": "hivemq"}
        self._connecting = True
        self.btn_connect.configure(text="Connecting...", state="disabled")

        transport = SyncTransport(room_code=code, display_name=name, broker_mode=rev_map.get(self.var_broker.get(), "auto"))
        engine = SyncEngine(self.vlc, transport, ui_queue=self.ui_queue)
        engine.sync_tracks = bool(self.var_sync_tracks.get())
        transport.on_event = engine.handle_remote_event
        transport.on_status = engine.set_transport_status
        self.transport, self.engine = transport, engine
        engine.start()

        def _worker() -> None:
            try:
                transport.connect()
                self.ui_queue.put({"kind": "connect_ok"})
            except Exception as exc:
                self.ui_queue.put({"kind": "connect_err", "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()

    def _disconnect(self) -> None:
        if self.engine is not None:
            self.engine.stop()
        if self.transport is not None:
            self.transport.disconnect()
        self.engine = None
        self.transport = None
        self._connecting = False
        self.btn_connect.configure(text="Connect to Private Room", state="normal")
        self._append_log("system", "Disconnected from room.")

    def _pick_vlc_exe(self) -> None:
        path = filedialog.askopenfilename(title="Select vlc.exe", filetypes=[("VLC", "vlc.exe"), ("Executables", "*.exe")])
        if path and os.path.isfile(path):
            self.cfg["vlc_path"] = path
            self._save_current_config()
            self._append_log("system", f"VLC path set to {path}")

    def _pick_and_open_movie(self) -> None:
        vlc_exe = find_vlc_executable(self.cfg.get("vlc_path", ""))
        if not vlc_exe:
            messagebox.showwarning(APP_NAME, "VLC was not found. Install VLC or click 'VLC Path'.")
            return
        init_dir = self.cfg.get("last_movie_dir", "")
        if not init_dir or not os.path.isdir(init_dir):
            init_dir = str(Path.home() / "Videos")
        movie_path = filedialog.askopenfilename(
            title="Choose movie file",
            initialdir=init_dir,
            filetypes=[("Video Files", "*.mkv *.mp4 *.avi *.mov *.m4v *.webm *.ts"), ("All Files", "*.*")],
        )
        if not movie_path:
            return
        self.cfg["vlc_path"] = vlc_exe
        self.cfg["last_movie_dir"] = str(Path(movie_path).parent)
        self._save_current_config()
        self._loaded_movie_name = Path(movie_path).name
        self.btn_pick_movie.configure(text="Opening VLC...", state="disabled")

        def _launch() -> None:
            try:
                self.vlc.launch(vlc_exe, movie_path, start_paused=True)
                self.ui_queue.put({"kind": "vlc_ready", "name": Path(movie_path).name})
            except Exception as exc:
                self.ui_queue.put({"kind": "vlc_err", "error": str(exc)})

        threading.Thread(target=_launch, daemon=True).start()

    def _pick_subtitle(self) -> None:
        if not self.vlc.get_status().connected:
            return
        sub_path = filedialog.askopenfilename(title="Select subtitle", filetypes=[("Subtitles", "*.srt *.ass *.ssa *.vtt *.sub"), ("All Files", "*.*")])
        if sub_path and self.vlc.add_subtitle(sub_path):
            self._append_log("system", f"Loaded subtitle: {Path(sub_path).name}")

    def _on_play_pause(self) -> None:
        if self.engine is None or not self.engine.toggle_play_pause_together():
            messagebox.showinfo(APP_NAME, "Connect to a room and open a movie in VLC first.")

    def _on_countdown(self) -> None:
        if self.engine is None or not self.engine.start_countdown():
            messagebox.showinfo(APP_NAME, "Connect to a room and open a movie in VLC first.")

    def _on_ready(self) -> None:
        if self.engine is None:
            return
        val = self.engine.toggle_ready()
        self.btn_ready.configure(text="✓ Ready!" if val else "✓ Ready", fg=_GREEN if val else _TEXT)

    def _on_sync_now(self) -> None:
        if self.engine is None or not self.engine.force_sync_to_leader():
            messagebox.showinfo(APP_NAME, "Make sure you have a movie open and another member is active.")

    def _adjust_offset(self, delta: float) -> None:
        if self.engine is not None:
            val = self.engine.adjust_movie_offset(delta)
            self.lbl_offset.configure(text=f"Offset: {val:+.1f}s")

    def _reset_offset(self) -> None:
        if self.engine is not None:
            self.engine.reset_movie_offset()
        self.lbl_offset.configure(text="Offset: 0.0s")

    def _send_reaction(self, emoji: str) -> None:
        if self.engine is not None:
            self.engine.send_reaction(emoji)

    def _on_audio_selected(self, _evt: Any = None) -> None:
        idx = self.combo_audio.current()
        if idx < 0:
            return
        if self.engine is not None:
            self.engine.select_audio_track(idx, broadcast=True)
        else:
            st = self.vlc.get_status()
            if 0 <= idx < len(st.audio_tracks):
                self.vlc.set_audio_track(int(st.audio_tracks[idx]["id"]))

    def _on_sub_selected(self, _evt: Any = None) -> None:
        idx = self.combo_sub.current()
        sub_idx = None if idx <= 0 else (idx - 1)
        if self.engine is not None:
            self.engine.select_subtitle_track(sub_idx, broadcast=True)
        else:
            st = self.vlc.get_status()
            if sub_idx is None:
                self.vlc.set_subtitle_track(-1)
            elif 0 <= sub_idx < len(st.subtitle_tracks):
                self.vlc.set_subtitle_track(int(st.subtitle_tracks[sub_idx]["id"]))

    def _on_sync_tracks_toggle(self) -> None:
        if self.engine is not None:
            self.engine.sync_tracks = bool(self.var_sync_tracks.get())

    def _send_chat(self) -> None:
        txt = self.var_chat.get().strip()
        if txt and self.engine is not None and self.engine.send_chat(txt):
            self.var_chat.set("")

    def _append_log(self, tag: str, text: str) -> None:
        stamp = time.strftime("%H:%M")
        self.txt_chat.configure(state="normal")
        self.txt_chat.insert("end", f"[{stamp}] ", "time")
        self.txt_chat.insert("end", f"{text}\n", tag)
        self.txt_chat.see("end")
        self.txt_chat.configure(state="disabled")

    def _tick(self) -> None:
        while True:
            try:
                evt = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            kind = evt.get("kind")
            if kind == "log":
                self._append_log(str(evt.get("tag", "system")), str(evt.get("text", "")))
            elif kind == "connect_ok":
                self._connecting = False
                self.btn_connect.configure(text="Disconnect", state="normal")
            elif kind == "connect_err":
                self._disconnect()
                messagebox.showerror(APP_NAME, f"Connection failed:\n{evt.get('error', '')}")
            elif kind == "vlc_ready":
                self.btn_pick_movie.configure(text="Pick Movie & Open VLC", state="normal")
                self._append_log("system", f"VLC ready ({evt.get('name', '')}).")
            elif kind == "vlc_err":
                self.btn_pick_movie.configure(text="Pick Movie & Open VLC", state="normal")
                messagebox.showerror(APP_NAME, f"Could not open VLC:\n{evt.get('error', '')}")

        self._refresh_ui()
        self.root.after(150, self._tick)

    def _refresh_ui(self) -> None:
        if self.engine is not None:
            snap = self.engine.get_snapshot()
        else:
            local = self.vlc.get_status() if self.vlc.is_running() else None
            snap = SyncSnapshot(local_vlc=local)

        count = len(snap.peers) + 1
        if snap.transport_state == "connected":
            if snap.peers:
                self.pill_label.configure(text=f"  ● {count} in room • {snap.broker_label} • {snap.sync_badge}  ", fg=_GREEN)
            else:
                self.pill_label.configure(text=f"  ● Waiting for friends • {snap.broker_label}  ", fg=_AMBER)
        elif snap.transport_state in {"connecting", "reconnecting"}:
            self.pill_label.configure(text="  ● Connecting...  ", fg=_AMBER)
        else:
            self.pill_label.configure(text="  ● Offline  ", fg=_MUTED)

        lv = snap.local_vlc
        if lv is not None and lv.connected:
            self.btn_subtitle.configure(state="normal")
            nm = lv.filename or self._loaded_movie_name or "Movie loaded"
            lt = f" ({format_hms(lv.length)})" if lv.length > 0 else ""
            self.lbl_movie_info.configure(text=f"Movie: {nm}{lt}", fg=_TEXT)
            my_line = f"You (VLC) • {lv.state.capitalize()} {format_hms(lv.pos)}" + (" • Ready ✓" if snap.ready else "")
            a_sig = tuple((int(t["id"]), str(t["label"])) for t in lv.audio_tracks)
            if a_sig != self._audio_sig:
                self._audio_sig = a_sig
                a_vals = [t["label"] for t in lv.audio_tracks] or ["Default"]
                self.combo_audio.configure(values=a_vals)
                self.combo_audio.current(0)
            s_sig = tuple((int(t["id"]), str(t["label"])) for t in lv.subtitle_tracks)
            if s_sig != self._sub_sig:
                self._sub_sig = s_sig
                s_vals = ["Off", *[t["label"] for t in lv.subtitle_tracks]]
                self.combo_sub.configure(values=s_vals)
                self.combo_sub.current(1 if lv.subtitle_tracks else 0)
        else:
            self.btn_subtitle.configure(state="disabled")
            self.lbl_movie_info.configure(text="No movie loaded yet", fg=_MUTED)
            my_line = "You (VLC) • No movie" + (" • Ready ✓" if snap.ready else "")
            if self._audio_sig:
                self._audio_sig = ()
                self.combo_audio.configure(values=("Default",))
                self.combo_audio.current(0)
            if self._sub_sig:
                self._sub_sig = ()
                self.combo_sub.configure(values=("Off",))
                self.combo_sub.current(0)

        lines = [my_line]
        mismatch = ""
        for p in snap.peers:
            plat = "VLC" if p.platform == "vlc" else "Web"
            st = f"{p.state.capitalize()} {format_hms(p.pos)}" if p.state in {"playing", "paused"} else "No movie"
            ping = f" • {int(round(p.ping_ms))}ms" if p.ping_ms is not None else ""
            rdy = " • Ready ✓" if p.ready else ""
            ldr = " [Leader]" if p.peer_id == snap.leader_id else ""
            lines.append(f"{p.name} ({plat}){ldr} • {st}{ping}{rdy}")
            if lv and lv.connected and lv.length > 0 and p.length > 0 and abs(lv.length - p.length) > 5 and not mismatch:
                mismatch = f"⚠ Movie length differs from {p.name} by {abs(lv.length - p.length)}s — use Offset if needed."

        self.lbl_people.configure(text="\n".join(lines))
        self.lbl_duration_warn.configure(text=mismatch)
        self.lbl_offset.configure(text=f"Offset: {snap.movie_offset_sec:+.1f}s")

    def _on_close(self) -> None:
        self._save_current_config()
        self._disconnect()
        self.vlc.detach()
        self.root.destroy()


def run_app() -> None:
    root = tk.Tk()
    CineRoomVlcApp(root)
    root.mainloop()
