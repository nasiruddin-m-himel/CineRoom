# CineRoom

**CineRoom** is a lightweight, end-to-end encrypted watch-party app for watching local movie files together across **Windows, Android, Mac, and iPhone**—with zero video uploading, zero media servers, and smooth multi-user playback sync.

🌐 **Open Web App (Zero Install):** https://nasiruddin-m-himel.github.io/CineRoom/  
💻 **Windows VLC Companion (`CineRoom-VLC.exe`):** Download from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest)

---

## Features

- **Cross-Platform & Multi-User:** Works on Windows, Android, Mac, and iPhone browsers—plus an optional Windows VLC companion (`CineRoom-VLC.exe`) that connects to the exact same room.
- **Zero Video Uploading:** Everyone plays their own local movie file directly from their device for full original quality and zero buffering.
- **Smooth Drift Correction:** Measures pairwise ping and clock offset, gently nudges playback speed (`1.04x` / `0.96x`) for minor drift (`0.35s – 1.8s`), and only hard-seeks on larger jumps (`> 1.8s`).
- **End-to-End Encrypted:** All playback controls, timestamps, display names, reactions, and chat messages are encrypted locally with **ChaCha20 + HMAC-SHA256** (`PBKDF2-HMAC-SHA256` key derivation from your Secret Room Code) over TLS (`wss://broker.emqx.io:8084/mqtt` with automatic `broker.hivemq.com` failover).
- **Watch Party Extras:**
  - **⏱️ 3-2-1 Group Countdown** to start movies together on cue
  - **✓ Ready Check** & live **People** roster (avatar, Web/VLC badge, timestamp, ping, Leader badge)
  - **Floating Emoji Reactions** (`❤️ 😂 😮 😭 🔥 🍿 👏 ⏸️`) & encrypted **Party Chat**
  - **✨ Ambient Cinema Glow**, **Theater Mode**, **Fullscreen**, and keyboard shortcuts (`Space`, `←/→`, `F`, `M`, `T`)
  - **External `.srt` / `.vtt` Subtitles** with `S / M / L` sizing
  - **Per-User Movie Offset** (`-1s / -0.5s / +0.5s / +1s`) and automatic duration-mismatch warning

---

## How to Use

### Option 1: Browser on Windows, Android, Mac, or iPhone (Easiest — Zero Install)
1. Everyone opens **https://nasiruddin-m-himel.github.io/CineRoom/** (or opens the downloaded `CineRoom.html` file in Chrome/Edge/Safari).
2. In the **Room** tab:
   - Enter **Your Name**.
   - Click **🎲** to generate a **Secret Room Code**, click **📋** to copy it, and share it privately with your friends.
   - Click **Connect to Room**.
3. Click **Choose Movie File** (or drag & drop your `.mp4`, `.mkv`, or `.webm` file onto the player).
   - Tap **+Sub** to load an external `.srt` or `.vtt` subtitle file.
4. Tap **✓ Ready**, then hit **⏱️ 3-2-1 Start** (or press Play) to watch together!

### Option 2: Windows VLC Companion (`CineRoom-VLC.exe`)
Use this on Windows if you're watching an `.mkv` file with Dolby AC3/DTS audio that web browsers play silently:
1. Make sure **[VLC Media Player](https://www.videolan.org/vlc/)** is installed.
2. Download **`CineRoom-VLC.exe`** from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest).
   - *First run note:* Windows SmartScreen may show *"Windows protected your PC"* for unsigned executables — click **More info** → **Run anyway**.
3. Enter your name and the **exact same Secret Room Code** your friends are using in the web app, click **Connect to Private Room**, and click **Pick Movie & Open VLC**.

---

## Building the Windows VLC Companion from Source

Requires **Python 3.11+** and **VLC Media Player** on Windows:

```bat
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt
.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed --name CineRoom-VLC --collect-data certifi main.py
```

Run tests:

```bat
.venv\Scripts\python.exe -m unittest tests/test_cineroom.py -v
```

---

## Project Structure

- `index.html` — Single-file cross-platform web app (pure-JS MQTT-over-WSS + ChaCha20/HMAC-SHA256)
- `main.py` — Windows VLC companion entry point
- `cineroom/crypto.py` — Cross-platform ChaCha20 + HMAC-SHA256 encryption
- `cineroom/transport.py` — Multi-user TLS MQTT transport with failover & per-peer ping/clock offset
- `cineroom/sync_engine.py` — Multi-user playback sync, echo suppression, countdown, and drift correction
- `cineroom/vlc_client.py` — Local VLC launcher and `127.0.0.1` HTTP controller
- `cineroom/ui.py` — Dark-themed Tkinter desktop interface
- `tests/test_cineroom.py` — Automated crypto, multi-user sync, and live TLS MQTT tests
