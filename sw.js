/* CineRoom Service Worker v3.0.0 — Serves P2P WebRTC & Relay byte-range chunks straight from RAM */
const DEFAULT_MAX_RANGE_BYTES = 524288; // 512 KB default
const MIN_RANGE_BYTES = 65536;          // 64 KB floor
const MAX_RANGE_BYTES = 2097152;        // 2 MB ceiling

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (!url.pathname.includes("/__cineroom_stream__/")) return;

  event.respondWith((async () => {
    try {
      const rest = url.pathname.split("/__cineroom_stream__/")[1] || "";
      const streamId = decodeURIComponent(rest.split("/")[0] || "");
      const size = parseInt(url.searchParams.get("size") || "0", 10);
      const mime = url.searchParams.get("mime") || "video/mp4";
      const reqChunk = parseInt(url.searchParams.get("chunk") || String(DEFAULT_MAX_RANGE_BYTES), 10);
      const maxBytes = Number.isFinite(reqChunk)
        ? Math.min(MAX_RANGE_BYTES, Math.max(MIN_RANGE_BYTES, reqChunk))
        : DEFAULT_MAX_RANGE_BYTES;

      if (!streamId || !Number.isFinite(size) || size <= 0) {
        return new Response("Invalid CineRoom stream parameters", { status: 400 });
      }

      if (event.request.method === "HEAD") {
        return new Response(null, {
          status: 200,
          headers: {
            "Content-Type": mime,
            "Content-Length": String(size),
            "Accept-Ranges": "bytes",
            "Cache-Control": "no-store",
          },
        });
      }

      const rangeHeader = event.request.headers.get("range") || "";
      let start = 0;
      let reqEnd = size - 1;
      const m = /bytes=(\d+)-(\d*)/i.exec(rangeHeader);
      if (m) {
        start = parseInt(m[1], 10);
        if (m[2]) reqEnd = parseInt(m[2], 10);
      }

      if (!Number.isFinite(start) || start < 0 || start >= size) {
        return new Response("", {
          status: 416,
          headers: { "Content-Range": `bytes */${size}` },
        });
      }

      const end = Math.min(size - 1, reqEnd, start + maxBytes - 1);

      let client = event.clientId ? await self.clients.get(event.clientId) : null;
      if (!client) {
        const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        client = wins[0] || null;
      }
      if (!client) {
        return new Response("CineRoom page client unavailable", { status: 503 });
      }

      const buf = await new Promise((resolve, reject) => {
        const mc = new MessageChannel();
        const timer = setTimeout(() => reject(new Error("Stream chunk timeout")), 30000);
        mc.port1.onmessage = (ev) => {
          clearTimeout(timer);
          if (ev.data && ev.data.error) reject(new Error(ev.data.error));
          else resolve(ev.data);
        };
        client.postMessage(
          { type: "CINEROOM_READ_RANGE", streamId, start, end },
          [mc.port2]
        );
      });

      return new Response(buf, {
        status: 206,
        headers: {
          "Content-Type": mime,
          "Content-Range": `bytes ${start}-${end}/${size}`,
          "Content-Length": String(buf.byteLength),
          "Accept-Ranges": "bytes",
          "Cache-Control": "no-store",
        },
      });
    } catch (err) {
      return new Response(String(err && err.message ? err.message : err), { status: 504 });
    }
  })());
});
