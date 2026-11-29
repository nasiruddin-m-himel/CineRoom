"""Cross-platform crypto, multi-user sync, and live TLS MQTT tests for CineRoom v2."""

from __future__ import annotations

import queue
import time
import unittest
import uuid

from cineroom.crypto import decrypt_payload, derive_room_secrets, encrypt_payload
from cineroom.sync_engine import SyncEngine
from cineroom.transport import SyncTransport
from cineroom.vlc_client import VlcStatus


class FakeVlc:
    def __init__(self, status: VlcStatus | None = None) -> None:
        self.status = status or VlcStatus(connected=True, state="playing", pos=100.0, length=3600, rate=1.0, filename="m.mkv")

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

    def test_multi_user_three_peers_and_drift(self) -> None:
        vlc = FakeVlc(VlcStatus(connected=True, state="playing", pos=200.0, length=3600, rate=1.0))
        tr = FakeTransport("peer-3", "Charlie")
        eng = SyncEngine(vlc, tr)
        eng.poll_once(now_mono=10.0, now_wall=1000.0)

        # Peer 1 (web) and Peer 2 (android/web) join
        eng.handle_remote_event({"type": "hello", "sender": "peer-1", "name": "Alice", "platform": "web"}, now_mono=10.1, now_wall=1000.1)
        eng.handle_remote_event({"type": "hello", "sender": "peer-2", "name": "Bob", "platform": "web"}, now_mono=10.2, now_wall=1000.2)
        snap = eng.get_snapshot()
        self.assertEqual(len(snap.peers), 2)

        # Peer 1 is leader (smallest id); heartbeat shows Charlie is 0.8s behind -> 1.04x nudge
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


if __name__ == "__main__":
    unittest.main()
