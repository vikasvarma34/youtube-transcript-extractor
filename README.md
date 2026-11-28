# YouTube Transcript Extractor

## 1. Project overview

Get the full text of an existing YouTube caption track, see its language, and copy the transcript. The project runs on macOS and offers two independent ways to use the same Python extractor:

| Access method | How it works |
| --- | --- |
| Chrome extension | Opens a side panel for the active YouTube video. Chrome launches a short-lived Python process through Native Messaging when you click **Get Transcript**. No website server is needed. |
| Local website | Serves a form at `http://127.0.0.1:8765/`. Paste a YouTube URL and submit it to the local FastAPI endpoint. The server runs only when started explicitly. |

The stack is Python, `youtube-transcript-api`, Requests, FastAPI, Uvicorn, and plain HTML, CSS, and JavaScript. The extension uses Chrome Manifest V3. Bash scripts manage local setup and startup.

Both frontends call the same extractor in `app/transcript.py`. It validates the URL and sends only the video ID to the caption library. Track priority is manual English, generated English, generated non-English, then manual non-English. The extractor assembles the captions in order and applies the conservative cleaning rules below. The extension receives the result as framed messages over standard input and output. The website receives it as a JSON response from `POST /api/transcript`.

```text
app/
  main.py             FastAPI routes and static file serving
  transcript.py       URL validation, caption retrieval, and cleaning
  native_host.py      One-request Native Messaging process
  static/             Website HTML, CSS, and JavaScript
extension/
  manifest.json       Permissions, toolbar action, and side panel
  background.js       Configures the toolbar action
  sidepanel.*         UI, active video detection, and clipboard
  native-client.js    Native port lifecycle and chunk validation
  icons/              Bundled PNG icons
scripts/
  setup-extension.sh  Registers the native host for one extension ID
  native-host.sh      Runs the host using the project virtual environment
  setup-macos.sh      Generates website service and bookmark files
  start-server.sh     Starts the website through launchctl
  stop-server.sh      Stops the website service
  server-status.sh    Checks the service and health endpoint
tests/                Python and JavaScript tests
requirements.txt      Pinned runtime dependencies
requirements-dev.txt  Runtime and test dependencies
.runtime/             Generated service files and logs, ignored by Git
```

## 2. Fresh installation

Use a macOS desktop login, Git if cloning, and Python 3.12 or later. Python 3.14.7 is the tested version; use it to reproduce the tested environment. Chrome 116+ is required for the extension. Node.js is only needed for the JavaScript tests; Node 26 was tested. Internet access is needed to install dependencies and retrieve captions. Setup scripts run as your user without `sudo`.

If the repository is not already on your Mac, clone your copy first. Substitute its actual remote URL:

```sh
git clone 'YOUR_REPOSITORY_URL' youtube-transcript-extractor
cd youtube-transcript-extractor
```

For all commands below, open a Terminal in the repository root. Confirm the interpreter version, create the virtual environment, and install runtime dependencies:

```sh
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
```

For development and tests, also run:

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
```

To restore on another Mac or after moving the repository, make sure the copy contains the extension, native host, launcher, and tests. Stop any service from the old location before moving if possible. Keep the old virtual environment out of the new checkout. If `.venv` was copied or moved with the project, rename it or remove it before recreating it with the commands above. Then load the extension from the new location and register its current ID. For website automation, rerun `./scripts/setup-macos.sh` and update the shell commands in Shortcuts. The Native Messaging registration and Shortcut commands use absolute paths.

## 3. Chrome extension installation and recovery

1. Open `chrome://extensions` and enable **Developer mode**.
2. Click **Load unpacked** and select the repository's `extension/` directory. Run `open ./extension` from the repository root if you need to locate it in Finder.
3. Copy the ID shown on the extension card. It is 32 characters using the letters `a` through `p`.
4. Run this command from the repository root with the current ID:

   ```sh
   ./scripts/setup-extension.sh 'PASTE_CURRENT_EXTENSION_ID_HERE'
   ```

5. Pin **YouTube Transcript Extractor** from Chrome's Extensions menu. Open a YouTube video, click the toolbar icon, then click **Get Transcript**. Click **Copy Transcript** when it finishes.

The extension works while the FastAPI server is stopped. It detects the active video without automatically extracting. Results remain linked to the video originally requested if you navigate during extraction.

- **Disabled:** Turn the extension back on at `chrome://extensions`. Confirm the current ID if communication fails.
- **Removed:** Load the unpacked extension again and register the newly displayed ID. An ID can change after reinstalling or moving the checkout.
- **Code changed:** Click **Reload** on the extension card, then reopen the side panel. If only Python code changed, the next request launches a fresh Python process.
- **ID or path changed:** Rerun the setup script with the current ID from the new checkout, even if the ID stayed the same. The script rewrites this project's registration to allow only the supplied extension origin.

Chrome reads this user-level registration:

```sh
cat "$HOME/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.youtube_transcript_extractor.host.json"
```

Check that `path` points to the current absolute `scripts/native-host.sh` path and that `allowed_origins` contains `chrome-extension://<current-id>/`. The launcher and `.venv/bin/python` must both exist and be executable. If Chrome reports an invalid response or the host disconnects unexpectedly, verify the Python environment, run the native host tests below, and inspect the side panel's developer console. Executing the launcher by itself does not test extraction because it expects a binary request on stdin.

## 4. Local website

Run from the repository root:

```sh
./scripts/start-server.sh
./scripts/server-status.sh
curl -fsS http://127.0.0.1:8765/health
open http://127.0.0.1:8765/
```

The [website](http://127.0.0.1:8765/) binds only to loopback. The [health endpoint](http://127.0.0.1:8765/health) returns `{"status":"ok"}`. This checks the app, independent of whether YouTube captions are reachable. The service survives closing Terminal and is not installed for login startup.

To stop it, run `./scripts/stop-server.sh`. The status script exits with 0 for healthy, 1 for stopped, or 2 for loaded but unhealthy.

### Restore Shortcuts and bookmarks

```sh
./scripts/setup-macos.sh
```

In macOS Shortcuts, create or update these two shortcuts. Add one **Run Shell Script** action to each and paste the corresponding full command printed by setup. The command templates below use `<absolute-repo-path>` to show where the generated path goes.

| Exact shortcut name | Shell command |
| --- | --- |
| YouTube Transcript - Start Server | `/bin/bash "<absolute-repo-path>/scripts/start-server.sh"` |
| YouTube Transcript - Stop Server | `/bin/bash "<absolute-repo-path>/scripts/stop-server.sh"` |

In Chrome, open Bookmark Manager, choose **Import bookmarks**, and select `.runtime/chrome-bookmarks.html` at the path printed by setup. It contains the **YouTube Transcript** folder with **Start Server**, **Stop Server**, and **Open Transcript Extractor**. Chrome may ask you to confirm **Open Shortcuts**. If you already have the bookmarks, update the Shortcut commands after moving the repository. The bookmark URLs refer to shortcut names and the fixed website URL.

## 5. Troubleshooting

| Symptom | What to do |
| --- | --- |
| Missing virtual environment | Recreate `.venv` with a compatible Python interpreter using section 2. |
| Missing dependencies | Run `.venv/bin/python -m pip install -r requirements.txt`. For test dependencies, install `requirements-dev.txt`. Then run `.venv/bin/python -m pip check`. |
| Extension disabled or removed | Re-enable it or load it unpacked. Check the extension's current ID and register it again if needed. |
| Native host not found | Rerun `./scripts/setup-extension.sh` with the actual ID. Confirm the registration file exists and points to the executable launcher. |
| Native host access denied | Compare the ID in Chrome with the one in `allowed_origins`. Rerun setup with the current ID. If Chrome is managed, check whether its administrator restricts Native Messaging. |
| Repository moved | Recreate the virtual environment, reload the unpacked extension from the new folder, and rerun native host setup. Regenerate website configuration and replace the Shortcut shell commands. Stop a stale loaded website service before starting the new one. |
| Port 8765 occupied | Identify the listener with `lsof -nP -iTCP:8765 -sTCP:LISTEN`. If it is the managed project service, use the stop script. Otherwise close it only if you recognize it and want to stop it. The extension does not use the port. |
| Captions unavailable or access restricted | Try another public video with captions. Videos may lack a caption track or be restricted, and YouTube can block or rate-limit requests. The app cannot transcribe audio or bypass these restrictions. |
| Website will not start | Run `./scripts/server-status.sh` and check `tail -n 80 .runtime/server.log` if the log exists. Use a macOS desktop login, check the virtual environment and port, then run `./scripts/stop-server.sh && ./scripts/start-server.sh` to clear an unhealthy loaded service. |
| Clipboard write fails | Use the read-only transcript box. Select all while focused in the box and press **⌘C**. Both frontends also try a fallback copy before offering manual copying. |

## 6. Testing and maintenance

From the repository root:

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node --test tests/test_extension.mjs
.venv/bin/python -m pip check
```

The automated tests do not depend on live YouTube. They cover the website, caption selection, cleaning, Native Messaging, extension URL detection, and exact reassembly of large Unicode transcripts.

For a manual end-to-end check:

1. Stop the website, then use the extension on a public YouTube video with captions. Verify that the active video is detected, extraction completes, and copying preserves the transcript. Try a long video and navigate to a different video while extracting to check the result's source link.
2. Start the website, check `/health`, and submit a public YouTube video with captions. Verify that the result can be copied. Try an invalid URL and confirm that an error appears.
3. Stop the website again if it is no longer needed.

Update dependencies in a separate branch, preferably in a fresh test virtual environment. Change the intended pins in `requirements.txt` or `requirements-dev.txt` and review any related transitive pin changes. Keep test-only tools out of the runtime file. Reinstall from the revised files in a clean environment, run both test suites and `pip check`, and try live extraction through both entry points before adopting the update. Caption-library changes deserve particular attention because YouTube's responses can change independently of this project.

## 7. Architecture and preservation rules

- Retrieve existing caption tracks only. Do not download audio or video, use AI processing, or add paid APIs.
- Keep extraction, validation, track selection, network handling, and cleaning in the shared Python extractor. Preserve caption order, spoken wording, Unicode, punctuation, and meaningful annotations. Do not translate, summarize, rewrite, deduplicate, or truncate captions.
- Remove only the explicit allowlist of sound cues in square brackets, such as `[music]` and `[applause]`. Preserve unknown cues, parenthesized content, and cues such as `[inaudible]`. Convert standalone `>>` speaker transitions into paragraph breaks. If cleaning fails or produces blank text, return the original assembled transcript.
- Preserve the website API and Chrome protocol. Native requests are UTF-8 JSON with a 4-byte native-order length prefix and a 64 KiB input limit. The host sends `start`, ordered zero-based `chunk` messages, and `complete`, or an `error` response. Chunks initially target 64,000 characters and every serialized response payload must be below 512 KiB.
- Preserve large transcripts exactly. The extension uses `connectNative()`, validates sequence, request ID and counts, and joins chunks without separators. Compare Python character counts with JavaScript Unicode code-point counts. Keep the full transcript in a read-only textarea and support full clipboard copies.
- The native launcher uses the project virtual environment and exits after one request. Keep stdout for protocol frames and diagnostics on stderr. The extension needs no persistent local server.
- Keep the project local and small. Do not add a database, authentication, telemetry, persistent transcript storage, or unnecessary dependencies.

## 8. Future AI agent recovery prompt

```text
Read README.md and inspect the existing repository. Restore the YouTube Transcript Extractor application and Chrome extension on my Mac. Reuse the existing implementation and setup scripts. Perform all safely automatable installation and verification steps, and provide only the Terminal commands and unavoidable manual steps I need to complete. Do not redesign or rebuild the project unnecessarily.
```
