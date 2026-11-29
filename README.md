# CineRoom

**CineRoom** is a lightweight, end-to-end encrypted watch-party app for watching movies together across **Windows, Android, Mac, and iPhone**—supporting **local files**, **1-Click Cloudflare Direct Stream (`CineRoom-Host.exe`)**, and **browser P2P RAM streaming** with smooth multi-user sync.

🌐 **Open Web App (Zero Install):** https://nasiruddin.me/CineRoom/  
📡 **Windows Host Streamer (`CineRoom-Host.exe`):** Download from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest)  
💻 **Windows VLC Companion (`CineRoom-VLC.exe`):** Download from [Releases](https://github.com/nasiruddin-m-himel/CineRoom/releases/latest)

---

## Features

- **1-Click Cloudflare Quick Tunnel Streamer (`CineRoom-Host.exe`):**
  - Only one person has the movie file? Run `CineRoom-Host.exe` on Windows, pick your movie (and optional `.srt` subtitle), and click **🚀 Start Stream Tunnel** (no account, no signup, unlimited bandwidth).
  - Paste the generated `https://....trycloudflare.com/...` URL into CineRoom's **🌐 Stream URL** bar → **Load for Everyone**—every friend on Windows, Android, Mac, or iPhone streams your original quality file directly through any router/CGNAT with instant seeking and zero disk download.
- **1-Click Room Invitation Links:** Click **🔗 Invite** to copy a private invite link (`https://nasiruddin.me/CineRoom/#room=...`). Friends open the link, enter their name, and click **Join Watch Party**—the secret room code stays inside `#hash` and is never sent to any server.
- **MKV Audio & Subtitle Track Picker + Room-Wide Sync & Sharing:**
  - Automatically reads embedded `.mkv` audio & text subtitle tracks (`.srt` / `.ass` / `.ssa` / `.vtt`) in the browser and in `CineRoom-VLC.exe`, syncs track switches across the room, and shares `.srt`/`.vtt` subtitles automatically.
- **Fullscreen Cinema HUD & Corner Overlays (`⛶ Fullscreen` or `F`):**
  - **Paused-by Badge:** Shows `⏸️ Paused by <Name> • HH:MM:SS` whenever someone pauses.
  - **Corner Chat Bubbles:** New chat messages float cleanly in the top-right corner for 6 seconds before fading away.
  - **Low-Opacity Quick-Chat & Facebook-Live Reaction Slider:** Appears subtly in fullscreen (brightens on hover/tap) so everyone can text or send floating emoji reactions with their name pill (`❤️ Maya`).
- **📡 Buffer & Internet Speed Radar + Smart Auto-Pause Popup:** Shows who has buffered how much, ping (`ms`), and pauses with a friendly popup showing **who is buffering** if someone's connection slows down.
- **End-to-End Encrypted:** ChaCha20 + HMAC-SHA256 (`PBKDF2-HMAC-SHA256`) over TLS MQTT with 3-broker auto-failover (`EMQX` → `HiveMQ` → `Mosquitto`).
