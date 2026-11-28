from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient
from requests import exceptions as network
from youtube_transcript_api import (
    AgeRestricted, FailedToCreateConsentCookie, InvalidVideoId, IpBlocked,
    NoTranscriptFound, PoTokenRequired, RequestBlocked, TranscriptsDisabled,
    VideoUnavailable, VideoUnplayable, YouTubeDataUnparsable, YouTubeRequestFailed,
    YouTubeTranscriptApiException,
)

from app import transcript
from app.main import app

ID = "dQw4w9WgXcQ"
URL = f"https://www.youtube.com/watch?v={ID}"
client = TestClient(app)


@pytest.fixture
def api(monkeypatch):
    api = Mock()
    monkeypatch.setattr(transcript, "YouTubeTranscriptApi", Mock(return_value=api))
    monkeypatch.setattr(transcript.time, "sleep", Mock())
    return api


def track(code, generated, *texts):
    return SimpleNamespace(
        language_code=code,
        is_generated=generated,
        fetch=Mock(return_value=type(
            "Fetched",
            (),
            {
                "video_id": ID,
                "language": "English" if code.startswith("en") else "Français",
                "language_code": code,
                "is_generated": generated,
                "__iter__": lambda self: iter(SimpleNamespace(text=text) for text in texts),
            },
        )()),
    )


@pytest.mark.parametrize("url", [
    "youtube.com/watch?v={id}", "https://www.youtube.com/watch?v={id}",
    "http://m.youtube.com/watch?v={id}", "youtu.be/{id}",
    "youtube.com/shorts/{id}", "youtube.com/live/{id}", "youtube.com/embed/{id}",
    "www.youtube-nocookie.com/embed/{id}",
    "  HTTPS://WWW.YOUTUBE.COM/watch?list=123&v={id}&t=10#chapter  ",
])
def test_supported_urls(url):
    assert transcript.extract_video_id(url.format(id=ID)) == ID


@pytest.mark.parametrize("url", [
    "", " ", "youtube.com/watch", "youtube.com/watch?v=short",
    "youtu.be/ABCDEFGHIJ!", "youtube.com.evil.test/watch?v={id}",
    "evil-youtube.com/watch?v={id}", "ftp://youtube.com/watch?v={id}",
    "https://youtube.com:9000/watch?v={id}", "https://user@youtube.com/watch?v={id}",
    "https://youtube.com/watch?v={id}&%76={id}", "youtube.com/playlist?list=123",
    "youtube.com/channel/{id}", "youtube.com/results?search_query={id}",
    "youtube.com/watch?v={id}&x=" + "a" * 4096,
])
def test_invalid_urls(url):
    with pytest.raises(transcript.TranscriptError, match="valid YouTube") as exc:
        transcript.extract_video_id(url.format(id=ID))
    assert exc.value.code == "INVALID_URL"


@pytest.mark.parametrize("choices,expected", [
    ([("en", True), ("en-GB", False), ("en", False)], 2),
    ([("en", True), ("en-US", False), ("en-GB", False)], 1),
    ([("fr", True), ("en-US", True), ("en", True)], 2),
    ([("fr", False), ("es", True), ("fr", True)], 1),
    ([("fr", False), ("es", False)], 0),
])
def test_caption_priority(api, choices, expected):
    tracks = [track(*choice, str(i)) for i, choice in enumerate(choices)]
    api.list.return_value = iter(tracks)
    assert transcript.extract_transcript(URL)["transcript"] == str(expected)
    api.list.assert_called_once_with(ID)
    tracks[expected].fetch.assert_called_once_with(preserve_formatting=False)


def test_response_schema_and_formatting(api):
    api.list.return_value = [track("en", True, "  Café\n世界! ", "\t ", "[music]   >> yes.")]
    response = client.post("/api/transcript", json={"url": URL})
    assert response.status_code == 200
    assert response.json() == {
        "video_id": ID, "language": "English", "language_code": "en",
        "is_generated": True, "transcript": "Café 世界!\n\nyes.",
    }


def test_long_transcript(api):
    snippets = ["a" * 100] * 10_000 + ["end"]
    api.list.return_value = [track("fr", False, *snippets)]
    assert transcript.extract_transcript(URL)["transcript"] == " ".join(snippets)


@pytest.mark.parametrize("tracks,code", [
    ([], "TRANSCRIPT_UNAVAILABLE"),
    ([track("en", True, "\n", " ")], "EMPTY_TRANSCRIPT"),
    ([track("en", True, None)], "UPSTREAM_ERROR"),
])
def test_empty_or_malformed_captions(api, tracks, code):
    api.list.return_value = tracks
    response = client.post("/api/transcript", json={"url": URL})
    assert response.json()["detail"]["code"] == code
    api.list.assert_called_once()


def test_timeouts(monkeypatch):
    request = Mock()
    monkeypatch.setattr(requests.Session, "request", request)
    with transcript.TimeoutSession() as session:
        assert session.verify is True
        session.get(URL)
        assert request.call_args.kwargs["timeout"] == (5, 15)
        session.get(URL, timeout=2)
        assert request.call_args.kwargs["timeout"] == 2
        assert session.get_adapter(URL).max_retries.total == 0


def wrapped_http_error(status):
    response = requests.Response()
    response.status_code = status
    try:
        raise network.HTTPError(response=response)
    except network.HTTPError as error:
        try:
            raise YouTubeRequestFailed(ID, error)
        except YouTubeRequestFailed as wrapped:
            return wrapped


@pytest.mark.parametrize("error", [
    network.ConnectTimeout(), network.ReadTimeout(), network.ConnectionError(),
    wrapped_http_error(502), wrapped_http_error(503), wrapped_http_error(504),
])
def test_retry_then_success(api, error):
    api.list.side_effect = [error, [track("en", False, "Hello")]]
    assert transcript.extract_transcript(URL)["transcript"] == "Hello"
    assert api.list.call_count == 2
    transcript.time.sleep.assert_called_once_with(0.3)


def test_retry_limit(api):
    api.list.side_effect = network.ReadTimeout
    response = client.post("/api/transcript", json={"url": URL})
    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "YOUTUBE_TIMEOUT"
    assert api.list.call_count == 2


@pytest.mark.parametrize("error,status,code", [
    (InvalidVideoId(ID), 400, "INVALID_URL"),
    (VideoUnavailable(ID), 404, "VIDEO_UNAVAILABLE"),
    (TranscriptsDisabled(ID), 404, "TRANSCRIPT_UNAVAILABLE"),
    (NoTranscriptFound(ID, ["en"], []), 404, "TRANSCRIPT_UNAVAILABLE"),
    (AgeRestricted(ID), 403, "VIDEO_RESTRICTED"),
    (VideoUnplayable(ID, "restricted", []), 403, "VIDEO_RESTRICTED"),
    (IpBlocked(ID), 503, "YOUTUBE_BLOCKED"),
    (RequestBlocked(ID), 503, "YOUTUBE_BLOCKED"),
    (wrapped_http_error(429), 503, "YOUTUBE_BLOCKED"),
    (PoTokenRequired(ID), 503, "YOUTUBE_TOKEN_REQUIRED"),
    (network.SSLError("private upstream detail"), 502, "NETWORK_ERROR"),
    (network.ProxyError(), 502, "NETWORK_ERROR"),
    (wrapped_http_error(403), 502, "YOUTUBE_REQUEST_FAILED"),
    (YouTubeDataUnparsable(ID), 502, "UPSTREAM_ERROR"),
    (FailedToCreateConsentCookie(ID), 502, "UPSTREAM_ERROR"),
    (YouTubeTranscriptApiException(), 502, "TRANSCRIPT_RETRIEVAL_FAILED"),
    (RuntimeError("private upstream detail"), 500, "INTERNAL_ERROR"),
])
def test_permanent_error_mapping(api, error, status, code):
    api.list.side_effect = error
    response = client.post("/api/transcript", json={"url": URL})
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert "private upstream detail" not in response.text
    api.list.assert_called_once()
    transcript.time.sleep.assert_not_called()


@pytest.mark.parametrize("body", ["{", "{}", '{"url":123}'])
def test_invalid_schema(api, body):
    assert client.post("/api/transcript", content=body).status_code == 422
    api.list.assert_not_called()


def test_invalid_url_response(api):
    response = client.post("/api/transcript", json={"url": "https://example.com"})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_URL"
    api.list.assert_not_called()


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("marker", [
    "music", "background music", "applause", "laugh", "laughs", "laughter",
    "laughing", "cough", "coughs", "coughing", "clears throat", "throat clearing",
    "snort", "snorts", "snorting", "gasp", "gasps", "gasping",
    "gasps and snorts", "sigh", "sighs", "sighing", "cheering", "clapping",
])
def test_cleaning_allowlist(marker):
    spaced = marker.upper().replace(" ", " \t ")
    assert transcript.clean_transcript(f"one[ \t{spaced} ]two") == "one two"


@pytest.mark.parametrize("original,expected", [
    ("a[MuSiC][applause]b", "a b"),
    ("A[music]>> B", "A\n\nB"),
    (">>  >> A. >> >> B. >>", "A.\n\nB."),
    ("A. \r\n \r\n [music] \n B.", "A.\n\nB."),
    ("Music, laughter and (music).", "Music, laughter and (music)."),
    ("[music playing] [laughter?] ([music]) [[music]]", "[music playing] [laughter?] ([music]) [[music]]"),
    ("x>>1 a>b a > b >>> x >>= 2", "x>>1 a>b a > b >>> x >>= 2"),
    ("um, uh, I I is, actually! Café 世界 مرحبا 1,234.50.", "um, uh, I I is, actually! Café 世界 مرحبا 1,234.50."),
])
def test_cleaning_exact_output_and_idempotence(original, expected):
    cleaned = transcript.clean_transcript(original)
    assert cleaned == expected
    assert transcript.clean_transcript(cleaned) == cleaned


def test_cleaning_preserves_all_other_content_in_order():
    first = "Ana: um, I I like music! (laughs) x>>1 Δ ≥ ٢."
    second = (
        "[inaudible] [unintelligible] [unclear] [crosstalk] [overlapping speech] "
        "[foreign language] [silence] [pause] [whispering] [speaker A] 歌詞♪"
    )
    assert transcript.clean_transcript(
        f"  {first}[background music]  >> \t{second} [sighs] "
    ) == f"{first}\n\n{second}"


def test_cleaning_long_transcript():
    paragraph = "um, I I like music. Café 世界 42! [unclear]"
    original = " >> ".join(f"{paragraph} [APPLAUSE]" for _ in range(30_000))
    assert len(original) > 1_000_000
    assert transcript.clean_transcript(original) == "\n\n".join([paragraph] * 30_000)


@pytest.mark.parametrize("fails", [False, True])
def test_cleaning_fallback_preserves_api_response(api, monkeypatch, caplog, fails):
    original = "[music] >> [clapping]"
    api.list.return_value = [track("en", True, original)]
    if fails:
        monkeypatch.setattr(transcript, "clean_transcript", Mock(side_effect=RuntimeError(original)))
    response = client.post("/api/transcript", json={"url": URL})
    assert response.status_code == 200
    assert response.json() == {
        "video_id": ID, "language": "English", "language_code": "en",
        "is_generated": True, "transcript": original,
    }
    if fails:
        assert "Transcript cleaning failed" in caplog.text
        assert original not in caplog.text
