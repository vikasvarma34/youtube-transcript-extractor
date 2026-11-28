import logging
import re
import socket
import time
from urllib.parse import parse_qs, urlsplit
from xml.etree.ElementTree import ParseError

import requests
from defusedxml.common import DefusedXmlException
from requests import exceptions as network
from urllib3.exceptions import NameResolutionError
from youtube_transcript_api import (
    AgeRestricted,
    FailedToCreateConsentCookie,
    InvalidVideoId,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeDataUnparsable,
    YouTubeRequestFailed,
    YouTubeTranscriptApi,
    YouTubeTranscriptApiException,
)

logger = logging.getLogger("uvicorn.error").getChild(__name__)
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
MAX_URL_LENGTH = 4096
CLEANING_TOKENS = re.compile(
    r"\[\s*(?:music|background\s+music|applause|laugh(?:s|ter|ing)?|"
    r"cough(?:s|ing)?|clears\s+throat|throat\s+clearing|snort(?:s|ing)?|"
    r"gasp(?:s\s+and\s+snorts|s|ing)?|sigh(?:s|ing)?|cheering|clapping)\s*\]"
    r"|(?<!\S)>>(?!\S)|[\[\]()]",
    re.IGNORECASE,
)
HORIZONTAL_SPACE = re.compile(r"[^\S\r\n]+")
LINE_BREAKS = re.compile(r" *\n(?: *\n)* *")


class TranscriptError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


INVALID_URL = (400, "INVALID_URL", "Enter a valid YouTube video URL.")
UNAVAILABLE = (404, "TRANSCRIPT_UNAVAILABLE", "No captions are available for this video.")
BLOCKED = (503, "YOUTUBE_BLOCKED", "YouTube blocked the caption request.")
UPSTREAM = (502, "UPSTREAM_ERROR", "YouTube returned unreadable caption data.")
ERRORS = (
    (InvalidVideoId, INVALID_URL),
    (VideoUnavailable, (404, "VIDEO_UNAVAILABLE", "This video is unavailable.")),
    ((TranscriptsDisabled, NoTranscriptFound), UNAVAILABLE),
    ((AgeRestricted, VideoUnplayable), (403, "VIDEO_RESTRICTED", "This video is restricted.")),
    (RequestBlocked, BLOCKED),
    (PoTokenRequired, (503, "YOUTUBE_TOKEN_REQUIRED", "YouTube requires a token to access these captions.")),
    (network.Timeout, (504, "YOUTUBE_TIMEOUT", "YouTube timed out. Try again.")),
    ((YouTubeDataUnparsable, FailedToCreateConsentCookie, ParseError,
      DefusedXmlException, network.JSONDecodeError), UPSTREAM),
    (network.RequestException, (502, "NETWORK_ERROR", "Could not connect to YouTube.")),
    (YouTubeTranscriptApiException, (502, "TRANSCRIPT_RETRIEVAL_FAILED", "Could not retrieve captions from YouTube.")),
)


def extract_video_id(url: str) -> str:
    if len(url) > MAX_URL_LENGTH:
        raise TranscriptError(*INVALID_URL)
    url = url.strip()
    if not url or any(char.isspace() or ord(char) < 32 for char in url):
        raise TranscriptError(*INVALID_URL)
    if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", url):
        url = "https://" + url

    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise TranscriptError(*INVALID_URL) from None

    if not host or parts.scheme not in {"http", "https"} or parts.netloc.lower() != host:
        raise TranscriptError(*INVALID_URL)

    path = parts.path.split("/")
    ids = parse_qs(parts.query, keep_blank_values=True).get("v", [])
    video_id = ""
    if len(ids) > 1:
        raise TranscriptError(*INVALID_URL)
    if host in YOUTUBE_HOSTS and parts.path == "/watch" and ids:
        video_id = ids[0]
    elif host == "youtu.be" and len(path) == 2:
        video_id = path[1]
    elif len(path) == 3 and (
        (host in YOUTUBE_HOSTS and path[1] in {"shorts", "live", "embed"})
        or (host == "www.youtube-nocookie.com" and path[1] == "embed")
    ):
        video_id = path[2]

    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise TranscriptError(*INVALID_URL)
    return video_id


class TimeoutSession(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (5, 15))
        return super().request(method, url, **kwargs)


def _track_priority(track):
    code = track.language_code.lower()
    if code == "en" or code.startswith("en-"):
        return int(track.is_generated), code != "en"
    return (2 if track.is_generated else 3), False


def clean_transcript(text: str) -> str:
    """Remove recognized cues and format speaker changes without rewriting speech."""
    groups: list[str] = []
    format_speakers = False

    def replace(match: re.Match[str]) -> str:
        token = match[0]
        if token in ("[", "("):
            groups.append("]" if token == "[" else ")")
        elif groups:
            if token == groups[-1]:
                groups.pop()
        elif token == ">>":
            return "\n\n" if format_speakers else token
        elif token.startswith("[") and not format_speakers:
            return " "

        return token

    text = CLEANING_TOKENS.sub(replace, text)
    # Removing a cue can expose a speaker marker next to it.
    groups.clear()
    format_speakers = True
    text = CLEANING_TOKENS.sub(replace, text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = HORIZONTAL_SPACE.sub(" ", text)
    return LINE_BREAKS.sub(
        lambda match: "\n\n" if match[0].count("\n") > 1 else "\n", text
    ).strip()


def _retrieve(api, video_id):
    try:
        tracks = list(api.list(video_id))
        if not tracks:
            raise TranscriptError(*UNAVAILABLE)
        fetched = min(tracks, key=_track_priority).fetch(preserve_formatting=False)
        transcript = " ".join(
            " ".join(snippet.text.split()) for snippet in fetched if snippet.text.strip()
        )
        result = {
            "video_id": fetched.video_id,
            "language": fetched.language,
            "language_code": fetched.language_code,
            "is_generated": fetched.is_generated,
            "transcript": transcript,
        }
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise TranscriptError(*UPSTREAM) from exc

    if (
        result["video_id"] != video_id
        or not isinstance(result["language"], str)
        or not isinstance(result["language_code"], str)
        or not isinstance(result["is_generated"], bool)
    ):
        raise TranscriptError(*UPSTREAM)
    if not transcript:
        raise TranscriptError(502, "EMPTY_TRANSCRIPT", "YouTube returned an empty transcript.")
    try:
        cleaned = clean_transcript(transcript)
        if cleaned.strip():
            result["transcript"] = cleaned
    except Exception:
        logger.warning("Transcript cleaning failed; using assembled text.")
    return result


def _upstream_status(exc):
    if isinstance(exc, YouTubeRequestFailed):
        exc = exc.__cause__ or exc.__context__
    if isinstance(exc, network.HTTPError) and exc.response is not None:
        return exc.response.status_code
    return None


def _retryable(exc):
    if isinstance(exc, (network.SSLError, network.ProxyError)):
        return False
    if isinstance(exc, network.ConnectionError):
        # Requests wraps urllib3 connection errors inside MaxRetryError.
        reason = getattr(exc.args[0], "reason", None) if exc.args else None
        if isinstance(reason, NameResolutionError):
            return getattr(reason.__cause__, "errno", None) == socket.EAI_AGAIN
        return True
    return isinstance(exc, network.Timeout) or _upstream_status(exc) in {502, 503, 504}


def _application_error(exc):
    if isinstance(exc, TranscriptError):
        return exc
    status = _upstream_status(exc)
    if status == 429:
        return TranscriptError(*BLOCKED)
    if status == 504:
        return TranscriptError(504, "YOUTUBE_TIMEOUT", "YouTube timed out. Try again.")
    if isinstance(exc, YouTubeRequestFailed):
        return TranscriptError(502, "YOUTUBE_REQUEST_FAILED", "YouTube rejected the caption request.")
    for exception_types, error in ERRORS:
        if isinstance(exc, exception_types):
            return TranscriptError(*error)
    logger.error("Unexpected transcript error type=%s", type(exc).__name__)
    return TranscriptError(500, "INTERNAL_ERROR", "An unexpected error occurred.")


def extract_transcript(url: str) -> dict:
    start = time.perf_counter()
    video_id = None
    attempts = 0
    try:
        video_id = extract_video_id(url)
        with TimeoutSession() as session:
            api = YouTubeTranscriptApi(http_client=session)
            attempts = 1
            try:
                result = _retrieve(api, video_id)
            except Exception as exc:
                if not _retryable(exc):
                    raise
                time.sleep(0.3)
                attempts += 1
                result = _retrieve(api, video_id)
    except Exception as exc:
        error = _application_error(exc)
        logger.warning(
            "Transcript failure video_id=%s duration_ms=%.1f attempts=%d code=%s cause=%s",
            video_id, (time.perf_counter() - start) * 1000, attempts, error.code, type(exc).__name__,
        )
        raise error from None

    logger.info(
        "Transcript success video_id=%s duration_ms=%.1f attempts=%d characters=%d",
        video_id, (time.perf_counter() - start) * 1000, attempts, len(result["transcript"]),
    )
    return result
