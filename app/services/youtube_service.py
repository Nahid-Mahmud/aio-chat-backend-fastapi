import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import requests
from youtube_transcript_api import (
    CouldNotRetrieveTranscript,
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    YouTubeTranscriptApi,
)
from youtube_transcript_api.proxies import WebshareProxyConfig

from app.core.config import Settings

VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
OEMBED_URL = "https://www.youtube.com/oembed"
REQUEST_TIMEOUT_SECONDS = 10


class YouTubeError(Exception):
    """Carries a message that is safe to show to the user."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Snippet:
    text: str
    start: float
    duration: float


@dataclass(frozen=True)
class Transcript:
    language_code: str
    snippets: list[Snippet]


def extract_video_id(url: str) -> str:
    raw = url.strip()
    if "://" not in raw:
        raw = f"https://{raw}"

    candidate = ""
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
    except ValueError as exc:
        raise YouTubeError("That is not a valid YouTube link.") from exc

    parts = [part for part in parsed.path.split("/") if part]
    if parsed.scheme in {"http", "https"}:
        if host == "youtu.be" and parts:
            candidate = parts[0]
        elif host in YOUTUBE_HOSTS and parts == ["watch"]:
            candidate = parse_qs(parsed.query).get("v", [""])[0]
        elif (
            host in YOUTUBE_HOSTS
            and len(parts) >= 2
            and parts[0] in {"shorts", "embed", "live"}
        ):
            candidate = parts[1]

    if not VIDEO_ID_RE.fullmatch(candidate):
        raise YouTubeError("That is not a valid YouTube link.")
    return candidate


def default_title(video_id: str) -> str:
    return f"YouTube video {video_id}"


def fetch_title(video_id: str) -> str:
    try:
        response = requests.get(
            OEMBED_URL,
            params={
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "format": "json",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        title = response.json().get("title")
    except (requests.RequestException, ValueError, AttributeError):
        return default_title(video_id)
    if not isinstance(title, str) or not title.strip():
        return default_title(video_id)
    return title.strip()[:300]


class _TimeoutSession(requests.Session):
    """youtube-transcript-api sets no timeout, so a stalled request would hang forever."""

    def request(self, *args, **kwargs) -> requests.Response:
        kwargs.setdefault("timeout", REQUEST_TIMEOUT_SECONDS)
        return super().request(*args, **kwargs)


def _build_api(settings: Settings) -> YouTubeTranscriptApi:
    if settings.youtube_proxy_username and settings.youtube_proxy_password:
        return YouTubeTranscriptApi(
            proxy_config=WebshareProxyConfig(
                proxy_username=settings.youtube_proxy_username,
                proxy_password=settings.youtube_proxy_password,
            ),
            http_client=_TimeoutSession(),
        )
    return YouTubeTranscriptApi(http_client=_TimeoutSession())


def fetch_transcript(video_id: str, settings: Settings) -> Transcript:
    try:
        available = list(_build_api(settings).list(video_id))
        if not available:
            raise YouTubeError("This video has no captions.")
        best = min(
            available,
            key=lambda t: (not t.language_code.startswith("en"), t.is_generated),
        )
        fetched = best.fetch()
    except (TranscriptsDisabled, NoTranscriptFound) as exc:
        raise YouTubeError("This video has no captions.") from exc
    except VideoUnavailable as exc:
        raise YouTubeError("This video is unavailable or private.") from exc
    except RequestBlocked as exc:
        raise YouTubeError(
            "YouTube is blocking requests from this server. Try again later."
        ) from exc
    except (CouldNotRetrieveTranscript, requests.RequestException) as exc:
        raise YouTubeError("Could not read this video's captions.") from exc

    return Transcript(
        language_code=best.language_code,
        snippets=[Snippet(s.text, s.start, s.duration) for s in fetched],
    )
