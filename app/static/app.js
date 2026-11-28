const form = document.querySelector("#extract-form");
const url = document.querySelector("#url");
const submit = document.querySelector("#submit");
const paste = document.querySelector("#paste");
const status = document.querySelector("#status");
const spinner = document.querySelector("#spinner");
const result = document.querySelector("#result");
const transcript = document.querySelector("#transcript");
const copy = document.querySelector("#copy");
const copyLabel = document.querySelector("#copy-label");
const copyStatus = document.querySelector("#copy-status");
const reset = document.querySelector("#reset");
const numberFormat = new Intl.NumberFormat();
let revision = 0;

function showStatus(message, error = false) {
  status.textContent = message;
  status.parentElement.toggleAttribute("data-error", error);
}

paste.addEventListener("click", async () => {
  const current = revision;
  try {
    const text = await navigator.clipboard.readText();
    if (current !== revision) return;
    url.value = text.trim();
    showStatus("");
  } catch {
    if (current !== revision) return;
    showStatus("Press ⌘V or Ctrl+V to paste your link.", true);
  }
  url.focus();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled) return;

  const link = url.value.trim();
  if (!link) {
    showStatus("Enter a YouTube video link.", true);
    url.focus();
    return;
  }

  revision++;
  submit.disabled = paste.disabled = url.disabled = true;
  spinner.hidden = false;
  showStatus("Extracting transcript...");
  const start = performance.now();

  try {
    const response = await fetch("/api/transcript", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: link }),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      showStatus(data?.detail?.message || "Could not extract the transcript. Try again.", true);
      return;
    }
    if (typeof data?.transcript !== "string" || typeof data.language !== "string") {
      showStatus("The server returned an unreadable response. Try again.", true);
      return;
    }
    const elapsed = performance.now() - start;
    document.querySelector("#elapsed").textContent =
      elapsed < 1000 ? `${Math.round(elapsed)} ms` : `${(elapsed / 1000).toFixed(2)} s`;
    document.querySelector("#characters").textContent = numberFormat.format(data.transcript.length);
    document.querySelector("#language").textContent = data.language;
    transcript.value = data.transcript;
    result.hidden = false;
    form.hidden = true;
    showStatus("");
    document.querySelector("#transcript-heading").focus();
  } catch {
    showStatus("Could not reach the local server. Check that it is running and try again.", true);
  } finally {
    spinner.hidden = true;
    submit.disabled = paste.disabled = url.disabled = false;
  }
});

copy.addEventListener("click", async () => {
  const current = revision;
  copyLabel.textContent = "Copy Transcript";
  copyStatus.textContent = "";
  try {
    await navigator.clipboard.writeText(transcript.value);
  } catch {
    if (current !== revision) return;
    transcript.focus();
    transcript.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      // The selected transcript can still be copied with the keyboard.
    }
    if (!copied) {
      copyStatus.textContent = "Transcript selected. Press ⌘C or Ctrl+C to copy.";
      return;
    }
    copy.focus();
  }
  if (current !== revision) return;
  copyLabel.textContent = "Copied!";
  copyStatus.textContent = "Transcript copied to the clipboard.";
});

reset.addEventListener("click", () => {
  revision++;
  result.hidden = true;
  transcript.value = "";
  copyLabel.textContent = "Copy Transcript";
  copyStatus.textContent = "";
  form.reset();
  form.hidden = false;
  showStatus("");
  url.focus();
});
