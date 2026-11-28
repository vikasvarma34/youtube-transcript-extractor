export const HOST = "com.youtube_transcript_extractor.host";

const youtube = new Set(["youtube.com", "www.youtube.com", "m.youtube.com"]);
const isVideoId = value => typeof value === "string" && value.length === 11 && /^[A-Za-z0-9_-]+$/.test(value);

export function detectVideo(tab) {
  if (typeof tab?.url !== "string" || tab.url.length > 4096 || /[\s\u0000-\u001f]/u.test(tab.url)) return null;
  let url;
  try {
    url = new URL(tab.url);
  } catch {
    return null;
  }
  const authority = /^https?:\/\/([^/?#]+)/i.exec(tab.url)?.[1];
  if (authority?.toLowerCase() !== url.hostname || !authority) return null;

  const ids = url.searchParams.getAll("v");
  if (ids.length > 1) return null;
  const [, kind, id, ...extra] = url.pathname.split("/");
  let candidate;
  if (youtube.has(url.hostname) && url.pathname === "/watch") candidate = ids[0];
  if (url.hostname === "youtu.be" && id === undefined) candidate = kind;
  if (extra.length === 0 && (
    (youtube.has(url.hostname) && ["shorts", "live", "embed"].includes(kind)) ||
    (url.hostname === "www.youtube-nocookie.com" && kind === "embed")
  )) candidate = id;
  return isVideoId(candidate) ? { url: tab.url, id: candidate, title: tab.title || "" } : null;
}

function protocolError() {
  return new Error("The transcript response was invalid or incomplete. Please retry.");
}

function positiveInteger(value) {
  return Number.isSafeInteger(value) && value > 0;
}

export function startExtraction(runtime, url, {
  requestId = crypto.randomUUID(), timeoutMs = 120_000,
} = {}) {
  let cancel = () => {};
  const promise = new Promise((resolve, reject) => {
    let port;
    let timer;
    let closed = false;
    let metadata;
    let chunks = [];
    function finish(error, result) {
      if (closed) return;
      closed = true;
      clearTimeout(timer);
      if (port) {
        port.onMessage.removeListener(onMessage);
        port.onDisconnect.removeListener(onDisconnect);
        port.disconnect();
      }
      chunks = [];
      metadata = undefined;
      if (error) reject(error);
      else resolve(result);
    }

    function onDisconnect() {
      const message = runtime.lastError?.message ?? "";
      if (/not found|not installed/i.test(message)) {
        finish(new Error("Native host not installed. Run the extension setup script."));
      } else if (/forbidden|denied|not allowed/i.test(message)) {
        finish(new Error("Native host access denied. Run setup with this extension’s ID."));
      } else {
        finish(new Error("The native host disconnected before finishing. Please retry."));
      }
    }

    function onMessage(message) {
      if (closed) return;
      if (message?.request_id !== requestId) return finish(protocolError());

      switch (message.type) {
        case "error":
          if (!metadata && typeof message.code === "string" && typeof message.message === "string" && message.message) {
            const error = new Error(message.message);
            error.code = message.code;
            return finish(error);
          }
          break;
        case "start":
          if (!metadata && positiveInteger(message.chunk_count) && positiveInteger(message.character_count)
              && message.chunk_count <= message.character_count && isVideoId(message.video_id)
              && typeof message.language === "string" && typeof message.language_code === "string"
              && typeof message.is_generated === "boolean") {
            metadata = message;
            return;
          }
          break;
        case "chunk":
          if (metadata && message.index === chunks.length && chunks.length < metadata.chunk_count
              && typeof message.text === "string" && message.text.length > 0) {
            chunks.push(message.text);
            return;
          }
          break;
        case "complete":
          if (metadata && message.chunk_count === metadata.chunk_count && chunks.length === metadata.chunk_count
              && Number.isSafeInteger(message.extraction_ms) && message.extraction_ms >= 0) {
            const transcript = chunks.join("");
            let count = 0;
            for (const _ of transcript) count++;
            if (count === metadata.character_count) {
              return finish(null, { ...metadata, transcript, extraction_ms: message.extraction_ms });
            }
          }
          break;
      }
      finish(protocolError());
    }

    cancel = () => finish(new DOMException("Extraction cancelled.", "AbortError"));
    try {
      port = runtime.connectNative(HOST);
      port.onMessage.addListener(onMessage);
      port.onDisconnect.addListener(onDisconnect);
      timer = setTimeout(() => finish(new Error("Extraction timed out. Please retry.")), timeoutMs);
      port.postMessage({ action: "extract_transcript", request_id: requestId, url });
    } catch {
      finish(new Error("Could not connect to the native host. Check the extension setup and retry."));
    }
  });
  return { promise, cancel };
}
