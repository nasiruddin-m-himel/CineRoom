# CineRoom

**CineRoom** is a lightweight, end-to-end encrypted watch-party app for watching movies together across **Windows, Android, Mac, and iPhone**—supporting both **local files** and **Direct Host-to-Friend P2P Streaming in RAM** (original file quality, not screen sharing, zero disk download for friends).

🌐 **Open Web App (Zero Install):** https://nasiruddin.me/CineRoom/  
💻 **Windows VLC Companion (`CineRoom-VLC.exe`):** Download from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest)

---

## Features

- **1-Click Room Invitation Links:** Click **🔗 Invite** to copy a private invite link (`https://nasiruddin.me/CineRoom/#room=...`). Friends open the link, enter their name, and click **Join Watch Party**—the secret room code stays inside the URL `#hash` and is never sent to any server.
- **Direct Host-to-Friend P2P File Streaming (In RAM):**
  - Have a movie file that your friend doesn't? Load your file, click **📡 Host Stream**, and your friend clicks **▶ Stream in RAM (No Download)**.
  - Your browser sends original file byte-ranges directly peer-to-peer over WebRTC (`RTCDataChannel`) straight into your friend's browser RAM via Service Worker (`sw.js`)—**original bit-for-bit quality, not screen sharing, instant seeking, and nothing saved to their disk**.
  - Subtitles (`.srt` / `.vtt`) loaded by the host are automatically shared with streaming friends too.
  - Friends who already have the file locally can still play their local copy in the exact same room.
- **📡 Buffer & Internet Speed Radar:** Click **Buffer & Speed** anytime to see how much each person has buffered/loaded, live upload/download speed, RAM cache size, ping (`ms`), and who has `🚀 Fast` vs `🐢 Slow Internet`.
- **Smart Auto-Pause & Waiting Popup:** If someone's internet buffers or stalls, CineRoom automatically pauses everyone and pops up a friendly waiting card showing **who is causing the pause**, their live buffer progress, a **🐢 Send Friendly Nudge** button, and a **▶ Resume Anyway** button—then resumes automatically once they're ready.
- **Smooth Drift Correction & End-to-End Encryption:** ChaCha20 + HMAC-SHA256 (`PBKDF2-HMAC-SHA256`) over TLS MQTT (`wss://broker.emqx.io:8084/mqtt` with automatic `broker.hivemq.com` failover), plus **⏱️ 3-2-1 Countdown**, **Floating Emoji Reactions**, **✨ Ambient Cinema Glow**, **Theater Mode**, and an optional Windows **VLC Companion** (`CineRoom-VLC.exe`).

---

## How to Use

### Option 1: Both Friends Have the Movie File
1. Open **https://nasiruddin.me/CineRoom/**.
2. Enter **Your Name**, click **Connect to Room**, and click **🔗 Invite** to send the link to your friends.
3. Each person clicks **📂 Choose Movie File** and picks their local file (zero internet bandwidth used for video).

### Option 2: Only You Have the Movie File (Direct P2P RAM Stream)
1. Open **https://nasiruddin.me/CineRoom/** and connect to your room.
2. Click **📂 Choose Movie File** (and **💬 +Sub** if you have `.srt` subtitles), then click **📡 Host Stream**.
3. Your friends open your **🔗 Invite** link, join the room, and click **▶ Stream in RAM (No Download)** when the banner appears!
   - *Tip:* `.mp4` and `.webm` stream with full audio in every browser (Windows, Android, Mac, iPhone). Some `.mkv` surround-audio tracks (AC3/DTS) may play silently in browsers.

### Option 3: Windows VLC Companion (`CineRoom-VLC.exe`)
For local `.mkv` movies with Dolby AC3/DTS audio on Windows, run **`CineRoom-VLC.exe`** from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest) with the same Secret Room Code to watch in VLC while staying synced with everyone else.
