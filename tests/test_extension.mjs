import assert from "node:assert/strict";
import test from "node:test";
import { detectVideo, HOST, startExtraction } from "../extension/native-client.js";

const id = "8mAITcNt710";
const videoUrl = `https://www.youtube.com/watch?v=${id}`;
const requestId = "test-request";
const start = (count = 1, length = 1) => ({
  type: "start", request_id: requestId, video_id: id, language: "English",
  language_code: "en", is_generated: false, chunk_count: count, character_count: length,
});
const chunk = (index, text) => ({ type: "chunk", request_id: requestId, index, text });
const complete = (count = 1) => ({
  type: "complete", request_id: requestId, chunk_count: count, extraction_ms: 10,
});

function fixture(timeoutMs = 1000) {
  function event() {
    const listeners = new Set();
    return {
      listeners,
      addListener: fn => listeners.add(fn),
      removeListener: fn => listeners.delete(fn),
      emit: data => [...listeners].forEach(fn => fn(data)),
    };
  }
  const sent = [];
  let disconnects = 0;
  const port = {
    onMessage: event(), onDisconnect: event(),
    postMessage: data => {
      assert.equal(port.onMessage.listeners.size, 1);
      assert.equal(port.onDisconnect.listeners.size, 1);
      sent.push(data);
    },
    disconnect: () => { disconnects++; port.onDisconnect.emit(); },
  };
  const runtime = { connectNative: name => { assert.equal(name, HOST); return port; } };
  const handle = startExtraction(runtime, videoUrl, { requestId, timeoutMs });
  return { ...handle, sent, port, runtime, disconnects: () => disconnects };
}

test("detects supported YouTube video URLs", () => {
  for (const url of [
    videoUrl, `http://youtube.com/watch?v=${id}&list=abc`, `https://m.youtube.com/watch?v=${id}`,
    `https://youtu.be/${id}?t=20`, `https://youtube.com/shorts/${id}`,
    `https://youtube.com/live/${id}`, `https://youtube.com/embed/${id}`,
    `https://www.youtube-nocookie.com/embed/${id}`,
  ]) assert.deepEqual(detectVideo({url, title: "Video"}), {url, title: "Video", id});
});

test("rejects unsupported pages, spoofing, malformed IDs, schemes and ports", () => {
  for (const url of [
    undefined, "about:blank", "https://youtube.com/playlist?list=x",
    "https://youtube.com/results?search_query=x", "https://youtube.com/@creator",
    `https://www.youtube.com.example.com/watch?v=${id}`,
    `https://user@youtube.com/watch?v=${id}`, `https://youtube.com:443/watch?v=${id}`,
    `ftp://youtube.com/watch?v=${id}`, `https://youtu.be/${id}/extra`,
    `https://youtube.com/watch?v=${id}&%76=${id}`,
    `https://www.youtube-nocookie.com/watch?v=${id}`, "https://youtu.be/short",
  ]) assert.equal(detectVideo({url}), null);
});

test("reconstructs more than 1.5 million code points exactly and accepts normal disconnection", async () => {
  const first = "  세계 😀\n\n".repeat(200_000);
  const second = "Last line.  ";
  const expected = first + second;
  let characters = 0;
  for (const _ of expected) characters++;
  assert.ok(characters > 1_500_000);
  assert.notEqual(expected.length, characters);
  const f = fixture();
  assert.deepEqual(f.sent, [{ action: "extract_transcript", request_id: requestId, url: videoUrl }]);
  const parts = [];
  for (let offset = 0; offset < first.length; offset += 63_000) {
    parts.push(first.slice(offset, offset + 63_000));
  }
  parts.push(second);
  f.port.onMessage.emit(start(parts.length, characters));
  parts.forEach((text, index) => f.port.onMessage.emit(chunk(index, text)));
  f.port.onMessage.emit(complete(parts.length));
  f.port.onDisconnect.emit();
  assert.equal((await f.promise).transcript, expected);
  assert.equal(f.disconnects(), 1);
  assert.equal(f.port.onMessage.listeners.size, 0);
  assert.equal(f.port.onDisconnect.listeners.size, 0);
});

for (const [name, messages] of Object.entries({
  "messages before metadata": [chunk(0, "x")],
  "out-of-order chunks": [start(2, 2), chunk(1, "x")],
  "duplicate chunks": [start(2, 2), chunk(0, "x"), chunk(0, "x")],
  "duplicate metadata": [start(), start()],
  "missing chunks": [start(), complete()],
  "incorrect request ID": [{ ...start(), request_id: "other" }],
  "incorrect character count": [start(), chunk(0, "xx"), complete()],
  "incorrect completion count": [start(), chunk(0, "x"), complete(2)],
  "invalid payload": [start(), chunk(0, 42)],
  "invalid metadata": [{ ...start(), chunk_count: -1 }],
})) {
  test(`rejects ${name}`, async () => {
    const f = fixture();
    messages.forEach(message => f.port.onMessage.emit(message));
    await assert.rejects(f.promise, /invalid or incomplete/);
    assert.equal(f.disconnects(), 1);
  });
}

test("preserves extraction errors", async () => {
  const f = fixture();
  f.port.onMessage.emit({ type: "error", request_id: requestId, code: "TRANSCRIPT_UNAVAILABLE", message: "No captions." });
  await assert.rejects(f.promise, { code: "TRANSCRIPT_UNAVAILABLE", message: "No captions." });
});

for (const [message, expected] of [
  ["Specified native messaging host not found.", /not installed/],
  ["Access to the specified native messaging host is forbidden.", /access denied/],
  [undefined, /disconnected before finishing/],
]) {
  test(`handles disconnection: ${message}`, async () => {
    const f = fixture();
    f.runtime.lastError = message && { message };
    f.port.onDisconnect.emit();
    await assert.rejects(f.promise, expected);
  });
}

test("cancels and ignores stale callbacks", async () => {
  const first = fixture();
  const [stale] = first.port.onMessage.listeners;
  first.cancel();
  await assert.rejects(first.promise, { name: "AbortError" });
  const second = fixture();
  stale(start());
  stale(chunk(0, "z"));
  stale(complete());
  for (const message of [start(), chunk(0, "x"), complete()]) second.port.onMessage.emit(message);
  assert.equal((await second.promise).transcript, "x");
  assert.equal(first.disconnects(), 1);
});

test("times out and disconnects", async () => {
  const f = fixture(5);
  await assert.rejects(f.promise, /timed out/);
  assert.equal(f.disconnects(), 1);
});
