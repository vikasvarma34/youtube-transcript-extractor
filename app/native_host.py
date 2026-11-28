"""Handle one Chrome Native Messaging transcript request over stdin/stdout."""

import json
import logging
import struct
import sys
import time
from typing import BinaryIO

from app.transcript import TranscriptError, extract_transcript

HEADER = struct.Struct("=I")
MAX_REQUEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 512 * 1024
CHUNK_CHARACTERS = 64_000
logger = logging.getLogger(__name__)


def read_exact(stream: BinaryIO, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        part = stream.read(size - len(data))
        if not part:
            raise EOFError("Incomplete native message.")
        data.extend(part)
    return bytes(data)


def read_message(stream: BinaryIO):
    size, = HEADER.unpack(read_exact(stream, HEADER.size))
    if not 0 < size <= MAX_REQUEST_BYTES:
        raise ValueError("Invalid native message length.")
    return json.loads(read_exact(stream, size).decode("utf-8"))


def encode_message(message: dict) -> bytes:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def write_frame(stream: BinaryIO, payload: bytes) -> None:
    if len(payload) >= MAX_RESPONSE_BYTES:
        raise ValueError("Native response exceeds the frame limit.")
    remaining = memoryview(HEADER.pack(len(payload)) + payload)
    while remaining:
        written = stream.write(remaining)
        if not written:
            raise BrokenPipeError
        remaining = remaining[written:]
    stream.flush()


def chunk_frames(request_id: str, text: str) -> list[bytes]:
    frames = []

    def add_chunk(chunk: str) -> None:
        payload = encode_message({
            "type": "chunk", "request_id": request_id, "index": len(frames), "text": chunk,
        })
        if len(payload) < MAX_RESPONSE_BYTES:
            frames.append(payload)
        elif len(chunk) > 1:
            midpoint = len(chunk) // 2
            add_chunk(chunk[:midpoint])
            add_chunk(chunk[midpoint:])
        else:
            raise ValueError("Native chunk cannot fit within the frame limit.")

    for offset in range(0, len(text), CHUNK_CHARACTERS):
        add_chunk(text[offset:offset + CHUNK_CHARACTERS])
    return frames


def valid_string(value: object) -> bool:
    return isinstance(value, str) and not any("\ud800" <= c <= "\udfff" for c in value)


def handle_request(source: BinaryIO, output: BinaryIO) -> None:
    request_id = None

    def send_error(code: str, message: str) -> None:
        write_frame(output, encode_message({
            "type": "error", "request_id": request_id, "code": code, "message": message,
        }))

    try:
        request = read_message(source)
    except (EOFError, ValueError, RecursionError):
        send_error("INVALID_REQUEST", "Invalid native message.")
        return

    if isinstance(request, dict) and valid_string(request.get("request_id")):
        request_id = request["request_id"]
    if not request_id or not valid_string(request.get("url")) or not isinstance(request.get("action"), str):
        send_error("INVALID_REQUEST", "Expected a request ID, action, and URL.")
        return
    if request["action"] != "extract_transcript":
        send_error("UNSUPPORTED_ACTION", "Only extract_transcript is supported.")
        return

    try:
        start = time.perf_counter()
        result = extract_transcript(request["url"])
        extraction_ms = round((time.perf_counter() - start) * 1000)
        text = result["transcript"]
        chunks = chunk_frames(request_id, text)
        metadata = encode_message({
            "type": "start", "request_id": request_id,
            "video_id": result["video_id"], "language": result["language"],
            "language_code": result["language_code"], "is_generated": result["is_generated"],
            "character_count": len(text), "chunk_count": len(chunks),
        })
        complete = encode_message({
            "type": "complete", "request_id": request_id,
            "chunk_count": len(chunks), "extraction_ms": extraction_ms,
        })
        if max(len(metadata), len(complete)) >= MAX_RESPONSE_BYTES:
            raise ValueError("Native metadata exceeds the frame limit.")
    except TranscriptError as error:
        send_error(error.code, str(error))
        return
    except Exception as error:
        logger.error("Native extraction failed (%s).", type(error).__name__)
        send_error("INTERNAL_ERROR", "An unexpected error occurred.")
        return

    write_frame(output, metadata)
    for chunk in chunks:
        write_frame(output, chunk)
    write_frame(output, complete)


def main() -> None:
    logging.basicConfig(stream=sys.stderr)
    # An unbuffered descriptor avoids retrying a failed write during interpreter shutdown.
    with open(sys.stdout.fileno(), "wb", buffering=0, closefd=False) as output:
        try:
            handle_request(sys.stdin.buffer, output)
        except BrokenPipeError:
            pass


if __name__ == "__main__":
    main()
