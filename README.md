# CineRoom

**CineRoom** is a lightweight, end-to-end encrypted watch-party app for watching movies together across **Windows, Android, Mac, and iPhone**—supporting both **local files** and **Direct Host-to-Friend P2P Streaming in RAM** (original file quality, not screen sharing, zero disk download for friends).

🌐 **Open Web App (Zero Install):** https://nasiruddin.me/CineRoom/  
💻 **Windows VLC Companion (`CineRoom-VLC.exe`):** Download from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest)

---

## Features

- **1-Click Room Invitation Links:** Click **🔗 Invite** to copy a private invite link (`https://nasiruddin.me/CineRoom/#room=...`). Friends open the link, enter their name, and click **Join Watch Party**—the secret room code stays inside the URL `#hash` and is never sent to any server.
- **Direct Host-to-Friend P2P File Streaming (In RAM):**
  - Have a movie file that your friend doesn't? Load your file, click **📡 Host Stream**, and your friend clicks **▶ Stream in RAM (No Download)**.
  - Sends original file byte-ranges directly peer-to-peer over WebRTC (`RTCDataChannel`) straight into your friend's browser RAM via Service Worker (`sw.js`)—**original quality, not screen sharing, instant seeking, and nothing saved to their disk**.
- **MKV Audio & Subtitle Track Picker + Room-Wide Sync & Sharing:**
  - Automatically reads embedded `.mkv` audio & text subtitle tracks (`.srt` / `.ass` / `.ssa` / `.vtt`) right in the browser and in **CineRoom-VLC.exe**.
  - Switching audio or subtitles updates everyone else in the room automatically, and loading/selecting `.srt` or extracted subtitles automatically shares them with friends in the room.
- **Fullscreen Cinema HUD & Corner Overlays (`⛶ Fullscreen` or `F`):**
  - **Paused-by Badge:** Shows `⏸️ Paused by <Name> • HH:MM:SS` right on screen whenever someone pauses.
  - **Corner Chat Bubbles:** New chat messages float cleanly in the top-right corner for 6 seconds before fading away.
  - **Low-Opacity Quick-Chat & Facebook-Live Reaction Slider:** Appears subtly in fullscreen (brightens on hover/tap) so everyone can text or tap floating emoji reactions with their name pill (`❤️ Maya`) without leaving fullscreen.
- **📡 Buffer & Internet Speed Radar:** Click **Buffer & Speed** anytime to see how much each person has buffered/loaded, live upload/download speed, RAM cache size, ping (`ms`), and who has `🚀 Fast` vs `🐢 Slow Internet`.
- **Smart Auto-Pause & Waiting Popup:** If someone's internet buffers or stalls, CineRoom automatically pauses everyone and pops up a waiting card showing **who is causing the pause**, their live buffer progress, a **🐢 Send Friendly Nudge** button, and **▶ Resume Anyway**—then resumes automatically once they're ready.
- **End-to-End Encryption & Extras:** ChaCha20 + HMAC-SHA256 (`PBKDF2-HMAC-SHA256`) over TLS MQTT (`wss://broker.emqx.io:8084/mqtt` with `broker.hivemq.com` failover), **⏱️ 3-2-1 Countdown**, **Floating Reactions**, **✨ Ambient Cinema Glow**, and **Theater Mode**.

---

## How to Use

### Option 1: Both Friends Have the Movie File
1. Open **https://nasiruddin.me/CineRoom/**.
2. Enter **Your Name**, click **Connect to Room**, and click **🔗 Invite** to send the link to your friends.
3. Each person clicks **📂 Choose Movie File** and picks their local file (`.mkv` embedded subtitles extract automatically into the **💬 Subs** dropdown!).

### Option 2: Only You Have the Movie File (Direct P2P RAM Stream)
1. Open **https://nasiruddin.me/CineRoom/** and connect to your room.
2. Click **📂 Choose Movie File** (and pick a subtitle or let `.mkv` subs extract), then click **📡 Host Stream**.
3. Your friends open your **🔗 Invite** link, join the room, and click **▶ Stream in RAM (No Download)**.

### Option 3: Windows VLC Companion (`CineRoom-VLC.exe`)
For `.mkv` movies with multiple audio languages or Dolby AC3/DTS surround sound on Windows, run **`CineRoom-VLC.exe`** from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest) with the same Secret Room Code—you get full **🔊 Audio** and **💬 Subs** track switching synced with everyone in the room.
