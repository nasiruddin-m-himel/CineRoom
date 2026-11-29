"""Multi-user VLC sync engine compatible with CineRoom.html."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from cineroom.vlc_client import VlcStatus


@dataclass
class PeerInfo:
    peer_id: str
    name: str = "Friend"
    platform: str = "web"
    state: str = "idle"
    pos: float = 0.0
    rate: float = 1.0
    filename: str = ""
    length: int = 0
    ready: bool = False
    sent_at: float = 0.0
    last_seen_mono: float = 0.0
    ping_ms: float | None = None


@dataclass
class SyncSnapshot:
    transport_state: str = "disconnected"
    broker_label: str = ""
    local_vlc: VlcStatus | None = None
    peers: list[PeerInfo] = field(default_factory=list)
    leader_id: str = ""
    sync_badge: str = "Waiting"
    movie_offset_sec: float = 0.0
    ready: bool = False


class SyncEngine:
    POLL_INTERVAL_SEC = 0.25
    HEARTBEAT_INTERVAL_SEC = 3.0
    PEER_TIMEOUT_SEC = 12.0
    SUPPRESS_REMOTE_SEC = 1.5

    def __init__(self, vlc: Any, transport: Any, ui_queue: queue.Queue[dict[str, Any]] | None = None) -> None:
        self.vlc = vlc
        self.transport = transport
        self.ui_queue = ui_queue

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._transport_state = "disconnected"
        self._broker_label = ""
        self._local_status = VlcStatus()
        self._last_vlc_state = "disconnected"
        self._last_vlc_pos = 0.0
        self._last_poll_mono = time.monotonic()
        self._last_heartbeat_mono = 0.0
        self._current_rate = 1.0
        self._suppress_until_mono = 0.0
        self._last_actor_id: str | None = None

        self._peers: dict[str, PeerInfo] = {}
        self._movie_offset_sec = 0.0
        self._ready = False
        self._sync_badge = "Waiting"
        self.sync_tracks = True

    def _push_ui(self, kind: str, **payload: Any) -> None:
        if self.ui_queue is not None:
            self.ui_queue.put({"kind": kind, **payload})

    def set_transport_status(self, state: str, detail: str = "") -> None:
        with self._lock:
            self._transport_state = state
            if state == "connected":
                self._broker_label = detail
            elif state == "disconnected":
                self._broker_label = ""
                self._peers.clear()
                self._sync_badge = "Waiting"
        if state == "connected":
            self._push_ui("log", tag="system", text=f"Connected to CineRoom via {detail} (E2E encrypted).")
        elif state == "disconnected" and detail:
            self._push_ui("log", tag="system", text=detail)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="cineroom-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception:
                pass
            if self._stop_event.wait(self.POLL_INTERVAL_SEC):
                break

    def _leader_id_locked(self) -> str:
        ids = [self.transport.client_id, *self._peers.keys()]
        if self._last_actor_id and self._last_actor_id in ids:
            return self._last_actor_id
        ids.sort()
        return ids[0]

    def get_snapshot(self) -> SyncSnapshot:
        with self._lock:
            now_wall = time.time()
            peer_list: list[PeerInfo] = []
            for p in self._peers.values():
                live_pos = p.pos
                if p.state == "playing" and p.sent_at > 0:
                    off = self.transport.get_peer_clock_offset(p.peer_id)
                    el = min(5.0, max(0.0, (now_wall + off) - p.sent_at))
                    live_pos = max(0.0, p.pos + el * p.rate)
                peer_list.append(PeerInfo(
                    peer_id=p.peer_id,
                    name=p.name,
                    platform=p.platform,
                    state=p.state,
                    pos=live_pos,
                    rate=p.rate,
                    filename=p.filename,
                    length=p.length,
                    ready=p.ready,
                    sent_at=p.sent_at,
                    last_seen_mono=p.last_seen_mono,
                    ping_ms=self.transport.get_peer_ping(p.peer_id),
                ))
            return SyncSnapshot(
                transport_state=self._transport_state,
                broker_label=self._broker_label,
                local_vlc=self._local_status,
                peers=peer_list,
                leader_id=self._leader_id_locked(),
                sync_badge=self._sync_badge,
                movie_offset_sec=self._movie_offset_sec,
                ready=self._ready,
            )

    def adjust_movie_offset(self, delta: float) -> float:
        with self._lock:
            self._movie_offset_sec = round(max(-300.0, min(300.0, self._movie_offset_sec + delta)), 1)
            return self._movie_offset_sec

    def reset_movie_offset(self) -> float:
        with self._lock:
            self._movie_offset_sec = 0.0
            return 0.0

    def toggle_ready(self) -> bool:
        with self._lock:
            self._ready = not self._ready
            val = self._ready
        if self.transport.connected:
            self.transport.send("ready", {"ready": val})
        return val

    def start_countdown(self) -> bool:
        cur = self.vlc.get_status()
        if not cur.connected:
            return False
        start_pos = cur.pos
        with self._lock:
            self._last_actor_id = self.transport.client_id
        if self.transport.connected:
            self.transport.send("countdown", {"seconds": 3, "start_pos": round(start_pos, 3), "sent_at": time.time()})
        self._schedule_local_countdown(3, start_pos, self.transport.display_name)
        return True

    def _schedule_local_countdown(self, seconds: int, start_pos: float, starter: str) -> None:
        def _worker() -> None:
            now_m = time.monotonic()
            with self._lock:
                self._suppress_until_mono = now_m + seconds + 1.5
            self.vlc.force_pause()
            self.vlc.seek(max(0.0, start_pos))
            self.vlc.set_rate(1.0)
            self._push_ui("log", tag="reaction", text=f"⏱ {starter} started 3-2-1 countdown!")
            for n in range(max(1, seconds), 0, -1):
                self._push_ui("log", tag="system", text=f"Starting in {n}...")
                time.sleep(1.0)
            self.vlc.force_resume()
            with self._lock:
                self._last_vlc_state = "playing"
                self._last_vlc_pos = max(0.0, start_pos)
                self._sync_badge = "In Sync"
            self._push_ui("log", tag="reaction", text="🎬 Enjoy the movie!")

        threading.Thread(target=_worker, daemon=True).start()

    def _build_payload(self, status: VlcStatus, rate: float, now_wall: float) -> dict[str, Any]:
        return {
            "pos": round(status.pos, 3),
            "state": status.state if status.connected and status.state in {"playing", "paused"} else "idle",
            "rate": round(rate, 3),
            "filename": status.filename,
            "length": status.length,
            "ready": self._ready,
            "sent_at": now_wall,
        }

    def poll_once(self, now_mono: float | None = None, now_wall: float | None = None) -> None:
        if now_mono is None:
            now_mono = time.monotonic()
        if now_wall is None:
            now_wall = time.time()

        status = self.vlc.get_status()
        events_to_send: list[tuple[str, dict[str, Any]]] = []
        expired_names: list[str] = []

        with self._lock:
            for pid in list(self._peers.keys()):
                if (now_mono - self._peers[pid].last_seen_mono) > self.PEER_TIMEOUT_SEC:
                    expired_names.append(self._peers[pid].name)
                    del self._peers[pid]

            self._local_status = status
            if not status.connected or status.state not in {"playing", "paused"}:
                self._last_vlc_state = status.state
                self._last_vlc_pos = status.pos
                self._last_poll_mono = now_mono
                if not self._peers:
                    self._sync_badge = "Waiting"
                if self.transport.connected and (now_mono - self._last_heartbeat_mono) >= self.HEARTBEAT_INTERVAL_SEC:
                    self._last_heartbeat_mono = now_mono
                    events_to_send.append(("heartbeat", self._build_payload(status, 1.0, now_wall)))
            else:
                was_active = self._last_vlc_state in {"playing", "paused"}
                if not was_active:
                    self._last_vlc_state = status.state
                    self._last_vlc_pos = status.pos
                    self._last_poll_mono = now_mono
                    self._current_rate = status.rate
                    self._last_heartbeat_mono = now_mono
                    if self.transport.connected:
                        events_to_send.append(("heartbeat", self._build_payload(status, 1.0, now_wall)))
                else:
                    if now_mono >= self._suppress_until_mono:
                        if status.state != self._last_vlc_state:
                            self._last_actor_id = self.transport.client_id
                            if abs(self._current_rate - 1.0) > 0.01:
                                self.vlc.set_rate(1.0)
                                self._current_rate = 1.0
                            etype = "play" if status.state == "playing" else "pause"
                            events_to_send.append((etype, self._build_payload(status, 1.0, now_wall)))
                            self._last_heartbeat_mono = now_mono
                        else:
                            dt = max(0.0, now_mono - self._last_poll_mono)
                            expected = dt * self._current_rate if status.state == "playing" else 0.0
                            thresh = 1.8 if status.state == "playing" else 1.2
                            if abs((status.pos - self._last_vlc_pos) - expected) > thresh:
                                self._last_actor_id = self.transport.client_id
                                events_to_send.append(("seek", self._build_payload(status, self._current_rate, now_wall)))
                                self._last_heartbeat_mono = now_mono
                    self._last_vlc_state = status.state
                    self._last_vlc_pos = status.pos
                    self._last_poll_mono = now_mono
                    if self.transport.connected and (now_mono - self._last_heartbeat_mono) >= self.HEARTBEAT_INTERVAL_SEC:
                        self._last_heartbeat_mono = now_mono
                        events_to_send.append(("heartbeat", self._build_payload(status, self._current_rate, now_wall)))

        for nm in expired_names:
            self._push_ui("log", tag="system", text=f"{nm} went offline.")
        for etype, payload in events_to_send:
            self.transport.send(etype, payload)

    def _estimate_target(self, peer_id: str, msg: dict[str, Any], now_wall: float, offset_sec: float) -> float:
        sent_at = float(msg.get("sent_at", now_wall))
        clk = self.transport.get_peer_clock_offset(peer_id)
        elapsed = min(2.5, max(0.0, (now_wall + clk) - sent_at))
        base = float(msg.get("pos", 0.0))
        rate = float(msg.get("rate", 1.0))
        adv = elapsed * rate if msg.get("state") == "playing" else 0.0
        return max(0.0, base + adv + offset_sec)

    def handle_remote_event(self, msg: dict[str, Any], now_mono: float | None = None, now_wall: float | None = None) -> None:
        if now_mono is None:
            now_mono = time.monotonic()
        if now_wall is None:
            now_wall = time.time()

        etype = str(msg.get("type", ""))
        sender = str(msg.get("sender", ""))
        sender_name = str(msg.get("name") or "Friend")
        platform = str(msg.get("platform") or "web")

        ui_logs: list[tuple[str, str]] = []
        reply_hb: dict[str, Any] | None = None
        countdown_args: tuple[int, float, str] | None = None

        with self._lock:
            if etype == "bye":
                old = self._peers.pop(sender, None)
                if old:
                    ui_logs.append(("system", f"{old.name} left the room."))
                if not self._peers:
                    self._sync_badge = "Waiting"
            else:
                is_new = sender not in self._peers
                peer = self._peers.get(sender)
                if peer is None:
                    peer = PeerInfo(peer_id=sender, name=sender_name, platform=platform, last_seen_mono=now_mono)
                    self._peers[sender] = peer
                else:
                    peer.name = sender_name
                    peer.platform = platform
                    peer.last_seen_mono = now_mono

                if is_new and etype != "hello":
                    ui_logs.append(("system", f"{sender_name} joined the room."))

                if etype == "hello":
                    ui_logs.append(("system", f"{sender_name} joined the room."))
                    self._update_peer_fields(peer, msg)
                    reply_hb = self._build_payload(self._local_status, self._current_rate, now_wall)
                elif etype == "chat":
                    txt = str(msg.get("text", "")).strip()
                    if txt:
                        ui_logs.append(("partner", f"{sender_name}: {txt}"))
                elif etype == "reaction":
                    em = str(msg.get("emoji", "")).strip()
                    if em:
                        ui_logs.append(("reaction", f"{sender_name} reacted {em}"))
                elif etype == "ready":
                    peer.ready = bool(msg.get("ready", False))
                    ui_logs.append(("system", f"{sender_name} is {'Ready ✓' if peer.ready else 'not ready'}."))
                elif etype == "countdown":
                    self._last_actor_id = sender
                    secs = int(msg.get("seconds", 3))
                    spos = max(0.0, float(msg.get("start_pos", 0.0)) + self._movie_offset_sec)
                    countdown_args = (secs, spos, sender_name)
                elif etype in {"play", "pause", "seek"}:
                    self._update_peer_fields(peer, msg)
                    self._last_actor_id = sender
                    self._apply_remote_playback(sender, etype, msg, now_mono, now_wall)
                elif etype == "heartbeat":
                    self._update_peer_fields(peer, msg)
                    self._maybe_correct_drift(peer, msg, now_mono, now_wall)
                elif etype == "track_change":
                    self._apply_remote_track_change(sender_name, msg, ui_logs)

        for tag, txt in ui_logs:
            self._push_ui("log", tag=tag, text=txt)
        if reply_hb is not None and self.transport.connected:
            self.transport.send("heartbeat", reply_hb)
        if countdown_args is not None and self._local_status.connected:
            self._schedule_local_countdown(*countdown_args)

    @staticmethod
    def _update_peer_fields(peer: PeerInfo, msg: dict[str, Any]) -> None:
        if "state" in msg:
            peer.state = str(msg.get("state", "idle"))
        if "pos" in msg:
            try:
                peer.pos = float(msg["pos"])
            except (TypeError, ValueError):
                pass
        if "rate" in msg:
            try:
                peer.rate = float(msg["rate"])
            except (TypeError, ValueError):
                pass
        if "filename" in msg:
            peer.filename = str(msg.get("filename", ""))
        if "length" in msg:
            try:
                peer.length = int(msg["length"])
            except (TypeError, ValueError):
                pass
        if "ready" in msg:
            peer.ready = bool(msg["ready"])
        if "sent_at" in msg:
            try:
                peer.sent_at = float(msg["sent_at"])
            except (TypeError, ValueError):
                pass

    def _apply_remote_playback(self, sender: str, etype: str, msg: dict[str, Any], now_mono: float, now_wall: float) -> None:
        cur = self.vlc.get_status()
        self._local_status = cur
        if not cur.connected:
            return
        target = self._estimate_target(sender, msg, now_wall, self._movie_offset_sec)
        if abs(self._current_rate - 1.0) > 0.01:
            self.vlc.set_rate(1.0)
            self._current_rate = 1.0
        self._suppress_until_mono = now_mono + self.SUPPRESS_REMOTE_SEC

        if etype == "pause":
            self.vlc.force_pause()
            if abs(cur.pos - target) > 0.9:
                self.vlc.seek(target)
            self._last_vlc_state = "paused"
            self._last_vlc_pos = target
        elif etype == "play":
            if abs(cur.pos - target) > 1.2:
                self.vlc.seek(target)
            self.vlc.force_resume()
            self._last_vlc_state = "playing"
            self._last_vlc_pos = target
        elif etype == "seek":
            self.vlc.seek(target)
            desired = str(msg.get("state", "paused"))
            if desired == "playing":
                self.vlc.force_resume()
                self._last_vlc_state = "playing"
            else:
                self.vlc.force_pause()
                self._last_vlc_state = "paused"
            self._last_vlc_pos = target
        self._sync_badge = "In Sync"

    def _maybe_correct_drift(self, peer: PeerInfo, msg: dict[str, Any], now_mono: float, now_wall: float) -> None:
        if not self._local_status.connected or self._local_status.state != "playing" or peer.state != "playing":
            return
        leader = self._leader_id_locked()
        if leader != peer.peer_id:
            if leader == self.transport.client_id:
                if abs(self._current_rate - 1.0) > 0.01:
                    self.vlc.set_rate(1.0)
                    self._current_rate = 1.0
                self._sync_badge = "Leader • In Sync"
            return
        if now_mono < self._suppress_until_mono:
            return

        target = self._estimate_target(peer.peer_id, msg, now_wall, self._movie_offset_sec)
        drift = target - self._local_status.pos
        if abs(drift) <= 0.35:
            if abs(self._current_rate - 1.0) > 0.01:
                self.vlc.set_rate(1.0)
                self._current_rate = 1.0
            self._sync_badge = "In Sync"
        elif abs(drift) <= 1.8:
            rate = 1.04 if drift > 0 else 0.96
            if abs(self._current_rate - rate) > 0.005:
                self.vlc.set_rate(rate)
                self._current_rate = rate
            self._sync_badge = "Catching up..."
        else:
            self.vlc.seek(target)
            if abs(self._current_rate - 1.0) > 0.01:
                self.vlc.set_rate(1.0)
                self._current_rate = 1.0
            self._suppress_until_mono = now_mono + 2.5
            self._last_vlc_pos = target
            self._sync_badge = "Re-syncing..."

    def toggle_play_pause_together(self) -> bool:
        cur = self.vlc.get_status()
        if not cur.connected:
            return False
        now_mono, now_wall = time.monotonic(), time.time()
        with self._lock:
            self._suppress_until_mono = now_mono + 0.8
            self._last_actor_id = self.transport.client_id
            if abs(self._current_rate - 1.0) > 0.01:
                self.vlc.set_rate(1.0)
                self._current_rate = 1.0
            if cur.state == "playing":
                self.vlc.force_pause()
                new_state, etype = "paused", "pause"
            else:
                self.vlc.force_resume()
                new_state, etype = "playing", "play"
            self._last_vlc_state = new_state
            self._last_vlc_pos = cur.pos
            self._last_poll_mono = now_mono
            payload = {
                "pos": round(cur.pos, 3),
                "state": new_state,
                "rate": 1.0,
                "filename": cur.filename,
                "length": cur.length,
                "ready": self._ready,
                "sent_at": now_wall,
            }
        self.transport.send(etype, payload)
        return True

    def force_sync_to_leader(self) -> bool:
        cur = self.vlc.get_status()
        if not cur.connected:
            return False
        now_mono, now_wall = time.monotonic(), time.time()
        with self._lock:
            leader = self._leader_id_locked()
            peer = self._peers.get(leader) or next((p for p in self._peers.values() if p.state in {"playing", "paused"}), None)
            if peer is None or peer.state not in {"playing", "paused"}:
                return False
            clk = self.transport.get_peer_clock_offset(peer.peer_id)
            el = min(5.0, max(0.0, (now_wall + clk) - peer.sent_at)) if peer.state == "playing" else 0.0
            target = max(0.0, peer.pos + el * peer.rate + self._movie_offset_sec)
            self._suppress_until_mono = now_mono + 2.0
            self._last_actor_id = peer.peer_id
            self.vlc.set_rate(1.0)
            self._current_rate = 1.0
            self.vlc.seek(target)
            if peer.state == "playing":
                self.vlc.force_resume()
            else:
                self.vlc.force_pause()
            self._last_vlc_state = peer.state
            self._last_vlc_pos = target
            self._sync_badge = "In Sync"
            pname = peer.name
        self._push_ui("log", tag="system", text=f"Synced directly to {pname}.")
        return True

    def send_chat(self, text: str) -> bool:
        cleaned = text.strip()
        if not cleaned or not self.transport.connected:
            return False
        if self.transport.send("chat", {"text": cleaned}):
            self._push_ui("log", tag="you", text=f"{self.transport.display_name}: {cleaned}")
            return True
        return False

    def send_reaction(self, emoji: str) -> bool:
        if not emoji or not self.transport.connected:
            return False
        if self.transport.send("reaction", {"emoji": emoji}):
            self._push_ui("log", tag="reaction", text=f"You reacted {emoji}")
            return True
        return False

    def select_audio_track(self, index: int, broadcast: bool = True) -> bool:
        """Switch VLC audio track by 0-based index and optionally broadcast to room."""
        cur = self.vlc.get_status()
        with self._lock:
            self._local_status = cur
            tracks = cur.audio_tracks
            if not cur.connected or index < 0 or index >= len(tracks):
                return False
            chosen = tracks[index]
        if not self.vlc.set_audio_track(int(chosen["id"])):
            return False
        if broadcast and self.sync_tracks and self.transport.connected:
            self.transport.send("track_change", {
                "kind": "audio",
                "index": index,
                "label": chosen["label"],
                "lang": chosen.get("lang", ""),
                "disabled": False,
            })
        return True

    def select_subtitle_track(self, index: int | None, broadcast: bool = True) -> bool:
        """Switch VLC subtitle track by 0-based index (None disables) and optionally broadcast."""
        cur = self.vlc.get_status()
        with self._lock:
            self._local_status = cur
            if not cur.connected:
                return False
            if index is None or index < 0:
                if not self.vlc.set_subtitle_track(-1):
                    return False
                if broadcast and self.sync_tracks and self.transport.connected:
                    self.transport.send("track_change", {
                        "kind": "subtitle",
                        "index": -1,
                        "label": "Off",
                        "lang": "",
                        "disabled": True,
                    })
                return True
            tracks = cur.subtitle_tracks
            if index >= len(tracks):
                return False
            chosen = tracks[index]
        if not self.vlc.set_subtitle_track(int(chosen["id"])):
            return False
        if broadcast and self.sync_tracks and self.transport.connected:
            self.transport.send("track_change", {
                "kind": "subtitle",
                "index": index,
                "label": chosen["label"],
                "lang": chosen.get("lang", ""),
                "disabled": False,
            })
        return True

    @staticmethod
    def _match_track(tracks: list[dict[str, Any]], msg: dict[str, Any]) -> dict[str, Any] | None:
        if not tracks:
            return None
        lang = str(msg.get("lang", "") or "").strip().lower()
        label = str(msg.get("label", "") or "").strip().lower()
        for t in tracks:
            t_lang = str(t.get("lang", "") or "").lower()
            t_lbl = str(t.get("label", "") or "").lower()
            if lang and t_lang and (t_lang == lang or t_lang.startswith(lang[:2]) or lang.startswith(t_lang[:2])):
                return t
            if label and t_lbl == label:
                return t
        try:
            idx = int(msg.get("index", -1))
        except (TypeError, ValueError):
            idx = -1
        if 0 <= idx < len(tracks):
            return tracks[idx]
        return None

    def _apply_remote_track_change(self, sender_name: str, msg: dict[str, Any], ui_logs: list[tuple[str, str]]) -> None:
        if not self.sync_tracks:
            return
        cur = self.vlc.get_status()
        self._local_status = cur
        if not cur.connected:
            return
        kind = str(msg.get("kind", ""))
        if kind == "audio":
            match = self._match_track(cur.audio_tracks, msg)
            if match is not None:
                self.vlc.set_audio_track(int(match["id"]))
                ui_logs.append(("system", f"🔊 {sender_name} switched audio to {match['label']}"))
        elif kind == "subtitle":
            if bool(msg.get("disabled", False)):
                self.vlc.set_subtitle_track(-1)
                ui_logs.append(("system", f"💬 {sender_name} turned subtitles Off"))
                return
            match = self._match_track(cur.subtitle_tracks, msg)
            if match is not None:
                self.vlc.set_subtitle_track(int(match["id"]))
                ui_logs.append(("system", f"💬 {sender_name} switched subtitles to {match['label']}"))
