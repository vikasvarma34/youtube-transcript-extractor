import { detectVideo, startExtraction } from "./native-client.js";

const byId = id => document.getElementById(id);
const get = byId("get");
const result = byId("result");
const transcript = byId("transcript");
const numberFormat = new Intl.NumberFormat();
let ownWindow;
let currentVideo;
let selectionVersion = 0;
let resultVersion = 0;
let completedText = "";
let pending = false;
let active;
let closed = false;

function updateButton() {
  get.disabled = !currentVideo || pending || !!active;
}

async function refreshVideo() {
  const version = ++selectionVersion;
  let detected;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.windowId === ownWindow) detected = detectVideo(tab);
  } catch {
    // An inaccessible or closing window has no selectable video.
  }
  if (version !== selectionVersion || closed) return undefined;
  currentVideo = detected;
  byId("video").textContent = detected?.title || (detected ? "YouTube video detected." : "Open a YouTube video to get its transcript.");
  updateButton();
  return detected;
}

function setError(message = "") {
  const error = byId("error");
  error.textContent = message;
  error.hidden = !message;
  byId("get-label").textContent = message ? "Retry" : "Get Transcript";
}

function showLoading(loading) {
  byId("loading").hidden = !loading;
  byId("loading-label").textContent = loading ? "Extracting transcript…" : "";
  updateButton();
}

function clearResult() {
  resultVersion++;
  result.hidden = true;
  completedText = "";
  transcript.value = "";
  byId("copy-label").textContent = "Copy Transcript";
  byId("copy-status").textContent = "";
}

get.addEventListener("click", async () => {
  if (pending || active) return;
  pending = true;
  updateButton();
  const selected = await refreshVideo();
  pending = false;
  if (!selected || closed) {
    updateButton();
    return;
  }
  setError();
  clearResult();
  const extraction = startExtraction(chrome.runtime, selected.url);
  active = extraction;
  showLoading(true);
  try {
    const data = await extraction.promise;
    if (active !== extraction || closed) return;
    byId("elapsed").textContent = data.extraction_ms < 1000
      ? `${data.extraction_ms} ms` : `${(data.extraction_ms / 1000).toFixed(2)} s`;
    byId("characters").textContent = numberFormat.format(data.character_count);
    byId("language").textContent = data.is_generated && !/auto-generated/i.test(data.language)
      ? `${data.language} (auto-generated)` : data.language;
    const source = byId("result-video");
    source.href = selected.url;
    source.textContent = selected.title || "the requested YouTube video";
    completedText = data.transcript;
    transcript.value = completedText;
    transcript.scrollTop = 0;
    result.hidden = false;
    byId("transcript-heading").focus();
  } catch (error) {
    if (active === extraction && !closed && error.name !== "AbortError") {
      setError(error.message);
    }
  } finally {
    if (active === extraction) {
      active = undefined;
      showLoading(false);
    }
  }
});

byId("cancel").addEventListener("click", () => {
  active?.cancel();
  active = undefined;
  showLoading(false);
  get.focus();
});

byId("copy").addEventListener("click", async () => {
  const version = resultVersion;
  const copyLabel = byId("copy-label");
  const status = byId("copy-status");
  copyLabel.textContent = "Copy Transcript";
  status.textContent = "";
  try {
    await navigator.clipboard.writeText(completedText);
  } catch {
    if (version !== resultVersion || closed) return;
    transcript.focus();
    transcript.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      // The transcript stays selected for manual copying.
    }
    if (!copied) {
      status.textContent = "Transcript selected. Press ⌘C or Ctrl+C to copy.";
      return;
    }
    byId("copy").focus();
  }
  if (version !== resultVersion || closed) return;
  copyLabel.textContent = "Copied!";
  status.textContent = "Transcript copied.";
});

byId("reset").addEventListener("click", () => {
  clearResult();
  setError();
  refreshVideo().then(() => get.focus());
});

function onActivated({ windowId }) {
  if (windowId === ownWindow) refreshVideo();
}

function onUpdated(_tabId, change, tab) {
  if (tab.windowId === ownWindow && tab.active &&
      ("url" in change || "title" in change || "status" in change)) refreshVideo();
}

window.addEventListener("pagehide", () => {
  closed = true;
  active?.cancel();
  active = undefined;
  chrome.tabs.onActivated.removeListener(onActivated);
  chrome.tabs.onUpdated.removeListener(onUpdated);
}, { once: true });

async function initialize() {
  try {
    ownWindow = (await chrome.windows.getCurrent()).id;
  } catch {
    byId("video").textContent = "Could not read the current tab. Reopen the side panel to retry.";
    return;
  }
  if (closed) return;
  chrome.tabs.onActivated.addListener(onActivated);
  chrome.tabs.onUpdated.addListener(onUpdated);
  await refreshVideo();
}

initialize();
