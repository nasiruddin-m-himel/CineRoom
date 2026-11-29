# CineRoom

**CineRoom** is a lightweight, end-to-end encrypted watch-party app for watching movies together across **Windows, Android, Mac, and iPhone**—supporting both **local files** and **synced Magnet / `.torrent` streaming**, with zero media servers and smooth multi-user playback sync.

🌐 **Open Web App (Zero Install):** https://nasiruddin.me/CineRoom/  
💻 **Windows VLC Companion (`CineRoom-VLC.exe`):** Download from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest)

---

## Features

- **1-Click Room Invitation Links:** Click **🔗 Invite** to copy a private invite link (`https://nasiruddin.me/CineRoom/#room=...`). Friends just open the link, enter their name, and click **Join Watch Party**—the secret room code stays inside the URL `#hash` and is never sent to any server.
- **Synced Magnet Links & `.torrent` Files:** Anyone in the room can paste a `magnet:?` link, drop a `.torrent` file, or click **📡 Share My File P2P** to seed their own local movie over WebRTC—every member in the room automatically loads and streams the same movie (and auto-loads `.srt`/`.vtt` subtitles inside the torrent).
- **📡 Buffer & Internet Speed Radar:** Click **Buffer & Speed** anytime to see how much of the movie each person has loaded (`0%–100%`), seconds buffered ahead, live download speed, ping (`ms`), and who has `🚀 Fast` vs `🐢 Slow Internet`.
- **Smart Auto-Pause & Waiting Popup:** If someone's internet buffers or stalls, CineRoom automatically pauses everyone and pops up a friendly waiting card showing **who is buffering**, their live load progress, a **🐢 Send Friendly Nudge** button, and a **▶ Resume Anyway** button—then resumes automatically once they're ready.
- **Smooth Drift Correction:** Measures pairwise ping and clock offset, gently nudges playback speed (`1.04x` / `0.96x`) for minor drift (`0.35s – 1.8s`), and only hard-seeks on larger jumps (`> 1.8s`).
- **End-to-End Encrypted:** All playback events, torrent switches, display names, reactions, and chat messages are encrypted locally with **ChaCha20 + HMAC-SHA256** (`PBKDF2-HMAC-SHA256` key derivation from your Secret Room Code) over TLS (`wss://broker.emqx.io:8084/mqtt` with automatic `broker.hivemq.com` failover).
- **Watch Party Extras:** **⏱️ 3-2-1 Group Countdown**, **✓ Ready Check**, **Floating Emoji Reactions**, **✨ Ambient Cinema Glow**, **Theater Mode**, external `.srt`/`.vtt` subtitles (`S/M/L`), per-user **Movie Offset**, and an optional Windows **VLC Companion** (`CineRoom-VLC.exe`) for `.mkv` files with Dolby AC3/DTS audio.

---

## How to Use

### Option 1: Browser on Windows, Android, Mac, or iPhone (Easiest — Zero Install)
1. Open **https://nasiruddin.me/CineRoom/**.
2. Enter **Your Name**, click **Connect to Room**, then click **🔗 Invite** and send the invite link to your friends.
   - Friends just tap your link, type their name, and click **🍿 Join Watch Party**.
3. Load a movie in any of 3 ways:
   - **Local File:** Click **📂 Local Movie** (or drag & drop `.mp4`/`.mkv`/`.webm`).
   - **Magnet / `.torrent`:** Click **🧲 Torrent**, paste a `magnet:?` link (or pick a `.torrent` file), and click **Load for Everyone**—everyone's player switches automatically.
   - **Share Your File P2P:** Load your local movie, then click **📡 Share My File P2P** so friends who don't have the file can stream it directly from you over WebRTC.
4. Click **📡 Buffer & Speed** anytime to check everyone's load percentage and internet speed.

### Option 2: Windows VLC Companion (`CineRoom-VLC.exe`)
Use this on Windows if you're watching a local `.mkv` file with Dolby AC3/DTS audio that browsers play silently:
1. Install **[VLC Media Player](https://www.videolan.org/vlc/)** and download **`CineRoom-VLC.exe`** from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest).
2. Enter your name and the **exact same Secret Room Code**, click **Connect to Private Room**, and click **Pick Movie & Open VLC**.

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
