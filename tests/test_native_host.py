import io
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

from app import native_host as host
from app.transcript import TranscriptError

ROOT = Path(__file__).resolve().parents[1]
REQUEST = {"action": "extract_transcript", "request_id": "test-é", "url": "https://youtu.be/9bZkp7q19f0"}


def frame(payload):
    if not isinstance(payload, bytes):
        payload = json.dumps(payload, ensure_ascii=True).encode()
    return struct.pack("=I", len(payload)) + payload


def decode(raw):
    messages = []
    while raw:
        size, = struct.unpack("=I", raw[:4])
        assert 0 < size < 512 * 1024
        assert len(raw) >= 4 + size
        messages.append(json.loads(raw[4:4 + size].decode("utf-8")))
        raw = raw[4 + size:]
    return messages


def exchange(raw):
    output = io.BytesIO()
    host.handle_request(io.BytesIO(raw), output)
    return decode(output.getvalue())


def result(text):
    return {"video_id": "9bZkp7q19f0", "language": "Korean",
            "language_code": "ko", "is_generated": True, "transcript": text}


def test_binary_protocol_with_partial_reads_and_writes():
    class Partial(io.BytesIO):
        flushes = 0

        def read(self, size):
            return super().read(min(size, 2))

        def write(self, data):
            return super().write(data[:3])

        def flush(self):
            self.flushes += 1

    assert host.read_message(Partial(frame(REQUEST))) == REQUEST
    output = Partial()
    host.write_frame(output, host.encode_message(REQUEST))
    assert decode(output.getvalue()) == [REQUEST]
    assert output.flushes == 1


@pytest.mark.parametrize("raw", [
    b"", b"\x01\x00", b"\x00" * 4, struct.pack("=I", 65537),
    struct.pack("=I", 20) + b"{}", frame(b"{"), frame(b"\xff"),
])
def test_invalid_frames(raw):
    message, = exchange(raw)
    assert (message["type"], message["request_id"], message["code"]) == ("error", None, "INVALID_REQUEST")


@pytest.mark.parametrize("request_data,code", [
    ([], "INVALID_REQUEST"),
    (None, "INVALID_REQUEST"),
    ({**REQUEST, "url": 42}, "INVALID_REQUEST"),
    ({**REQUEST, "request_id": ""}, "INVALID_REQUEST"),
    ({**REQUEST, "request_id": "\ud800"}, "INVALID_REQUEST"),
    ({**REQUEST, "action": None}, "INVALID_REQUEST"),
    ({**REQUEST, "action": "run_command"}, "UNSUPPORTED_ACTION"),
])
def test_request_validation(request_data, code, monkeypatch):
    monkeypatch.setattr(host, "extract_transcript", lambda _: pytest.fail("Invalid request reached extraction"))
    assert exchange(frame(request_data))[0]["code"] == code


def test_complete_transcript_and_metadata(monkeypatch):
    text = ('  مرحبا 世界 😀\n\n"\\\t\x00\x01 ' * 80_000) + "\nend  "
    assert len(text) > 1_500_000
    calls = []

    def extract(url):
        calls.append(url)
        return result(text)

    monkeypatch.setattr(host, "extract_transcript", extract)
    start, *chunks, complete = exchange(frame(REQUEST) + frame(REQUEST))
    assert calls == [REQUEST["url"]]
    assert start == {
        "type": "start", "request_id": REQUEST["request_id"], "video_id": "9bZkp7q19f0",
        "language": "Korean", "language_code": "ko", "is_generated": True,
        "character_count": len(text), "chunk_count": len(chunks),
    }
    assert [m["index"] for m in chunks] == list(range(len(chunks)))
    assert all(m["type"] == "chunk" and m["request_id"] == REQUEST["request_id"] for m in chunks)
    assert "".join(m["text"] for m in chunks) == text
    assert complete == {"type": "complete", "request_id": REQUEST["request_id"],
                        "chunk_count": len(chunks), "extraction_ms": complete["extraction_ms"]}
    assert complete["extraction_ms"] >= 0


def test_chunk_subdivision_and_escaping(monkeypatch):
    text = "\x00" * 64_000 + "😀" * 64_000
    frames = host.chunk_frames("id", text)
    assert max(map(len, frames)) < 512 * 1024
    monkeypatch.setattr(host, "MAX_RESPONSE_BYTES", 200_000)
    frames = host.chunk_frames("id", text)
    assert len(frames) > 2
    assert max(map(len, frames)) < 200_000
    assert "".join(json.loads(payload)["text"] for payload in frames) == text


@pytest.mark.parametrize("error,expected", [
    (TranscriptError(404, "TRANSCRIPT_UNAVAILABLE", "No captions are available for this video."),
     ("TRANSCRIPT_UNAVAILABLE", "No captions are available for this video.")),
    (RuntimeError("private detail"), ("INTERNAL_ERROR", "An unexpected error occurred.")),
])
def test_error_propagation(error, expected, monkeypatch):
    def fail(_):
        raise error

    monkeypatch.setattr(host, "extract_transcript", fail)
    assert exchange(frame(REQUEST)) == [{
        "type": "error", "request_id": REQUEST["request_id"],
        "code": expected[0], "message": expected[1],
    }]


def test_launcher_exits_on_validation_failure_from_other_directory(tmp_path):
    proc = subprocess.run(
        [ROOT / "scripts/native-host.sh"], cwd=tmp_path,
        input=frame({**REQUEST, "url": "https://example.com"}) * 2,
        capture_output=True, timeout=5, check=True,
    )
    message, = decode(proc.stdout)
    assert message["code"] == "INVALID_URL"
    assert message["request_id"] == REQUEST["request_id"]


def test_process_exits_after_success_with_stdin_still_open():
    code = (
        "from app import native_host as host; "
        "host.extract_transcript = lambda _: dict(video_id='id', language='English', "
        "language_code='en', is_generated=False, transcript='One\\n\\nTwo'); host.main()"
    )
    with subprocess.Popen([sys.executable, "-c", code], cwd=ROOT,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(frame(REQUEST) * 2)
            proc.stdin.flush()
            assert proc.wait(timeout=5) == 0
            assert [m["type"] for m in decode(proc.stdout.read())] == ["start", "chunk", "complete"]
        finally:
            if proc.poll() is None:
                proc.kill()


def test_launcher_exits_cleanly_on_broken_pipe():
    with subprocess.Popen([ROOT / "scripts/native-host.sh"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        proc.stdout.close()
        _, stderr = proc.communicate(frame({**REQUEST, "action": "unknown"}), timeout=5)
    assert proc.returncode == 0
    assert stderr == b""
