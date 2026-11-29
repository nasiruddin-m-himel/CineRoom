"""CineRoom v2 E2E crypto (PBKDF2-SHA256 + ChaCha20 + HMAC-SHA256).

Bit-for-bit compatible with CineRoom.html (pure-JS browser/Android client).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

_PBKDF2_SALT = b"cineroom-v2-salt"
_PBKDF2_ITERATIONS = 5000


def normalize_room_code(room_code: str) -> str:
    return room_code.strip().lower()


def derive_room_secrets(room_code: str) -> tuple[str, bytes, bytes]:
    """Return (topic, enc_key_32b, mac_key_32b) matching CineRoom.html."""
    norm = normalize_room_code(room_code)
    if not norm:
        raise ValueError("Room code cannot be empty.")
    topic_id = hashlib.sha256(f"cineroom:v2:topic:{norm}".encode("utf-8")).hexdigest()[:32]
    master = hashlib.pbkdf2_hmac(
        "sha256",
        norm.encode("utf-8"),
        _PBKDF2_SALT,
        _PBKDF2_ITERATIONS,
        dklen=64,
    )
    return f"cineroom/v2/{topic_id}/events", master[:32], master[32:64]


def _chacha20_xor(enc_key: bytes, nonce12: bytes, data: bytes) -> bytes:
    """RFC 8439 ChaCha20 with counter=1 (little-endian 32-bit prefix)."""
    nonce16 = struct.pack("<I", 1) + nonce12
    cipher = Cipher(algorithms.ChaCha20(enc_key, nonce16), mode=None)
    enc = cipher.encryptor()
    return enc.update(data)


def encrypt_payload(enc_key: bytes, mac_key: bytes, data: dict[str, Any]) -> bytes:
    """Encrypt dict to base64(nonce12 + hmac16 + ciphertext)."""
    plain = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    nonce = os.urandom(12)
    ct = _chacha20_xor(enc_key, nonce, plain)
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()[:16]
    return base64.b64encode(nonce + tag + ct)


def decrypt_payload(enc_key: bytes, mac_key: bytes, blob: bytes | str) -> dict[str, Any] | None:
    """Verify HMAC-SHA256 tag and decrypt ChaCha20 payload; return None if invalid."""
    try:
        raw_in = blob.encode("ascii") if isinstance(blob, str) else blob
        raw = base64.b64decode(raw_in, validate=True)
        if len(raw) < 29:
            return None
        nonce = raw[:12]
        tag = raw[12:28]
        ct = raw[28:]
        expected = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected):
            return None
        plain = _chacha20_xor(enc_key, nonce, ct)
        parsed = json.loads(plain.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None
