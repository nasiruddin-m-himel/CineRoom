"""Cross-platform crypto, multi-user sync, track sync, and live TLS MQTT tests for CineRoom v2."""

from __future__ import annotations

import queue
import time
import unittest
import uuid

from cineroom.crypto import decrypt_payload, derive_room_secrets, encrypt_payload
from cineroom.sync_engine import SyncEngine
from cineroom.transport import SyncTransport
from cineroom.vlc_client import VlcClient, VlcStatus, parse_vlc_streams
import os
import tempfile
from unittest import mock


class FakeVlc:
    def __init__(self, status: VlcStatus | None = None) -> None:
        self.status = status or VlcStatus(
            connected=True,
            state="playing",
            pos=100.0,
            length=3600,
            rate=1.0,
            filename="m.mkv",
            audio_tracks=[
                {"id": 1, "label": "English • AAC", "lang": "eng"},
                {"id": 2, "label": "Japanese • AAC", "lang": "jpn"},
            ],
            subtitle_tracks=[
                {"id": 3, "label": "English • ASS", "lang": "eng"},
                {"id": 4, "label": "Spanish • SRT", "lang": "spa"},
            ],
        )
        self.selected_audio: int | None = None
        self.selected_sub: int | None = None

    def get_status(self) -> VlcStatus:
        return VlcStatus(**self.status.__dict__)

    def force_pause(self) -> bool:
        self.status.state = "paused"
        return True

    def force_resume(self) -> bool:
        self.status.state = "playing"
        return True

    def seek(self, seconds: float) -> bool:
        self.status.pos = max(0.0, float(seconds))
        return True

    def set_rate(self, rate: float) -> bool:
        self.status.rate = float(rate)
        return True

    def set_audio_track(self, stream_id: int) -> bool:
        self.selected_audio = stream_id
        return True

    def set_subtitle_track(self, stream_id: int) -> bool:
        self.selected_sub = stream_id
        return True


class FakeTransport:
    def __init__(self, client_id: str, name: str) -> None:
        self.client_id = client_id
        self.display_name = name
        self.connected = True
        self.sent: list[tuple[str, dict]] = []

    def get_peer_ping(self, _pid: str) -> float | None:
        return 35.0

    def get_peer_clock_offset(self, _pid: str) -> float:
        return 0.0

    def send(self, etype: str, payload: dict | None = None) -> bool:
        self.sent.append((etype, dict(payload or {})))
        return True


class TestCineRoomV2(unittest.TestCase):
    def test_crypto_roundtrip_and_tamper(self) -> None:
        t1, e1, m1 = derive_room_secrets("  Star-Movie-99 ")
        t2, e2, m2 = derive_room_secrets("star-movie-99")
        self.assertEqual((t1, e1, m1), (t2, e2, m2))
        self.assertTrue(t1.startswith("cineroom/v2/"))

        msg = {"v": 2, "type": "chat", "text": "hello everyone 🍿"}
        blob = encrypt_payload(e1, m1, msg)
        self.assertEqual(decrypt_payload(e2, m2, blob), msg)

        _, e_bad, m_bad = derive_room_secrets("wrong-room")
        self.assertIsNone(decrypt_payload(e_bad, m_bad, blob))
        self.assertIsNone(decrypt_payload(e1, m1, blob[:-4] + b"AAAA"))

    def test_vlc_stream_parsing(self) -> None:
        info = {
            "category": {
                "meta": {"filename": "anime.mkv"},
                "Stream 0": {"Type": "Video", "Codec": "HEVC"},
                "Stream 1": {"Type": "Audio", "Language": "Japanese", "Description": "Original", "Codec": "AAC"},
                "Stream 2": {"Type": "Audio", "Language": "English", "Description": "Dub", "Codec": "AAC"},
                "Stream 4": {"Type": "Subtitle", "Language": "English", "Description": "Full", "Codec": "SSA/ASS"},
            }
        }
        audio, subs = parse_vlc_streams(info)
        self.assertEqual([t["id"] for t in audio], [1, 2])
        self.assertEqual(audio[0]["lang"], "japanese")
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0]["id"], 4)

    def test_track_selection_and_remote_sync(self) -> None:
        vlc = FakeVlc()
        tr = FakeTransport("peer-1", "Alex")
        eng = SyncEngine(vlc, tr)
        eng.poll_once(now_mono=10.0, now_wall=1000.0)
        tr.sent.clear()

        # Local audio switch broadcasts track_change
        self.assertTrue(eng.select_audio_track(1, broadcast=True))
        self.assertEqual(vlc.selected_audio, 2)
        self.assertEqual(tr.sent[-1][0], "track_change")
        self.assertEqual(tr.sent[-1][1]["kind"], "audio")
        self.assertEqual(tr.sent[-1][1]["lang"], "jpn")

        # Remote subtitle switch matches by language
        eng.handle_remote_event({
            "type": "track_change",
            "sender": "peer-2",
            "name": "Maya",
            "kind": "subtitle",
            "index": 0,
            "label": "Spanish",
            "lang": "spa",
            "disabled": False,
        })
        self.assertEqual(vlc.selected_sub, 4)

        # Remote subtitle Off
        eng.handle_remote_event({
            "type": "track_change",
            "sender": "peer-2",
            "name": "Maya",
            "kind": "subtitle",
            "index": -1,
            "disabled": True,
        })
        self.assertEqual(vlc.selected_sub, -1)

    def test_multi_user_three_peers_and_drift(self) -> None:
        vlc = FakeVlc(VlcStatus(connected=True, state="playing", pos=200.0, length=3600, rate=1.0))
        tr = FakeTransport("peer-3", "Charlie")
        eng = SyncEngine(vlc, tr)
        eng.poll_once(now_mono=10.0, now_wall=1000.0)

        eng.handle_remote_event({"type": "hello", "sender": "peer-1", "name": "Alice", "platform": "web"}, now_mono=10.1, now_wall=1000.1)
        eng.handle_remote_event({"type": "hello", "sender": "peer-2", "name": "Bob", "platform": "web"}, now_mono=10.2, now_wall=1000.2)
        snap = eng.get_snapshot()
        self.assertEqual(len(snap.peers), 2)

        eng.handle_remote_event(
            {"type": "heartbeat", "sender": "peer-1", "name": "Alice", "state": "playing", "pos": 200.8, "rate": 1.0, "sent_at": 1001.0},
            now_mono=11.0,
            now_wall=1001.0,
        )
        self.assertAlmostEqual(vlc.status.rate, 1.04)

    def test_live_mqtt_three_clients_exchange(self) -> None:
        room = f"cr-v2-test-{uuid.uuid4().hex}"
        q_b: queue.Queue[dict] = queue.Queue()
        q_c: queue.Queue[dict] = queue.Queue()

        a = SyncTransport(room, "Alice", client_id="a-" + uuid.uuid4().hex[:6], broker_mode="emqx")
        b = SyncTransport(room, "Bob", client_id="b-" + uuid.uuid4().hex[:6], broker_mode="emqx", on_event=q_b.put)
        c = SyncTransport(room, "Cara", client_id="c-" + uuid.uuid4().hex[:6], broker_mode="emqx", on_event=q_c.put)
        try:
            a.connect()
            b.connect()
            c.connect()
            a.send("reaction", {"emoji": "🍿"})
            a.send("chat", {"text": "group movie night!"})

            for q in (q_b, q_c):
                seen = set()
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline and not {"reaction", "chat"}.issubset(seen):
                    try:
                        seen.add(q.get(timeout=0.5).get("type"))
                    except queue.Empty:
                        pass
                self.assertTrue({"reaction", "chat"}.issubset(seen), f"Missing events: {seen}")
        finally:
            a.disconnect()
            b.disconnect()
            c.disconnect()

    def test_force_resume_wakes_stopped_vlc(self) -> None:
        client = VlcClient()
        queries: list[str] = []
        states = iter([
            VlcStatus(connected=True, state="stopped", pos=0.0, length=0),
            VlcStatus(connected=True, state="playing", pos=0.1, length=1200),
        ])
        with mock.patch.object(client, "get_status", side_effect=lambda: next(states)):
            with mock.patch.object(client, "_request", side_effect=lambda q, timeout=1.5: queries.append(q) or {}) as _:
                self.assertTrue(client.force_resume())
        self.assertEqual(queries, ["?command=pl_play"])

    def test_force_resume_falls_back_to_load_file_when_playlist_empty(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".mkv", delete=False) as tf:
            tmp_movie = tf.name
        try:
            client = VlcClient()
            client._last_movie_path = tmp_movie
            queries: list[str] = []
            states = iter([
                VlcStatus(connected=True, state="stopped", pos=0.0, length=0),
                VlcStatus(connected=True, state="stopped", pos=0.0, length=0),
            ])
            with mock.patch.object(client, "get_status", side_effect=lambda: next(states)):
                with mock.patch.object(client, "_request", side_effect=lambda q, timeout=1.5: queries.append(q) or {}):
                    self.assertTrue(client.force_resume())
            self.assertEqual(queries[0], "?command=pl_play")
            self.assertTrue(queries[1].startswith("?command=in_play&input="))
        finally:
            os.unlink(tmp_movie)

    def test_launch_uses_no_one_instance_and_autostart(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".exe", delete=False) as ve, \
             tempfile.NamedTemporaryFile(suffix=".mkv", delete=False) as me:
            vlc_exe, mv_file = ve.name, me.name
        try:
            launched_cmds: list[list[str]] = []
            client = VlcClient()
            fake_proc = mock.Mock()
            fake_proc.poll.return_value = None
            paused_calls: list[str] = []

            def fake_popen(cmd, **_kwargs):
                launched_cmds.append(list(cmd))
                return fake_proc

            with mock.patch("subprocess.Popen", side_effect=fake_popen):
                with mock.patch.object(client, "get_status", return_value=VlcStatus(connected=True, state="playing", pos=0.2, length=3600)):
                    with mock.patch.object(client, "force_pause", side_effect=lambda: paused_calls.append("pause") or True):
                        with mock.patch.object(client, "seek", side_effect=lambda s: paused_calls.append(f"seek:{s}") or True):
                            client.launch(vlc_exe, mv_file, start_paused=True)
            cmd = launched_cmds[0]
            self.assertIn("--no-one-instance", cmd)
            self.assertIn("--playlist-autostart", cmd)
            self.assertNotIn("--start-paused", cmd)
            self.assertEqual(paused_calls, ["pause", "seek:0"])
        finally:
            os.unlink(vlc_exe)
            os.unlink(mv_file)


if __name__ == "__main__":
    unittest.main()
