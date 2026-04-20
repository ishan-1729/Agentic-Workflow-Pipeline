"""URL normalization and platform detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "si",
}

_MULTIPLE_SLASHES = re.compile(r"/{2,}")


@dataclass(frozen=True)
class NormalizedUrl:
    raw_url: str
    normalized_url: str
    domain: str
    platform: str


def normalize_and_classify(raw_url: str) -> NormalizedUrl:
    normalized = normalize_url(raw_url)
    domain = urlsplit(normalized).hostname or ""
    return NormalizedUrl(
        raw_url=raw_url,
        normalized_url=normalized,
        domain=domain,
        platform=detect_platform(normalized),
    )


def normalize_url(raw_url: str) -> str:
    """Normalize a URL enough to deduplicate common copied-link variants."""
    candidate = raw_url.strip()
    if not candidate:
        raise ValueError("empty URL")

    parsed = urlsplit(candidate)
    if not parsed.scheme and not parsed.netloc:
        candidate = f"https://{candidate}"
        parsed = urlsplit(candidate)

    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"unsupported URL scheme: {parsed.scheme}")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise ValueError("URL is missing a host")
    if any(character.isspace() for character in hostname):
        raise ValueError("URL host contains whitespace")

    netloc = hostname
    if parsed.port and not _is_default_port(scheme, parsed.port):
        netloc = f"{netloc}:{parsed.port}"

    path = _normalize_path(parsed.path)
    query = _normalize_query(parsed.query)

    return urlunsplit((scheme, netloc, path, query, ""))


def detect_platform(url: str) -> str:
    """Classify a normalized URL into the supported platform types."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()

    if host in {"x.com", "twitter.com", "mobile.twitter.com"} or host.endswith(
        ".x.com"
    ):
        return "x"
    if host == "github.com" or host.endswith(".github.com"):
        return "github"
    if host in {"githubusercontent.com", "raw.githubusercontent.com"}:
        return "github"
    if host in {"youtube.com", "youtu.be"} or host.endswith(".youtube.com"):
        return "youtube"
    if host == "arxiv.org" or host.endswith(".arxiv.org"):
        return "arxiv"
    if host in {"openai.com", "chatgpt.com"} or host.endswith(".openai.com"):
        return "openai"
    if host in {"anthropic.com", "claude.ai"} or host.endswith(".anthropic.com"):
        return "anthropic"
    if path.endswith(".pdf"):
        return "pdf"
    return "web"


def _is_default_port(scheme: str, port: int) -> bool:
    return (scheme == "http" and port == 80) or (scheme == "https" and port == 443)


def _normalize_path(path: str) -> str:
    if not path:
        return ""

    decoded = unquote(path)
    collapsed = _MULTIPLE_SLASHES.sub("/", decoded)
    escaped = quote(collapsed, safe="/:@!$&'()*+,;=-._~")

    if escaped != "/" and escaped.endswith("/"):
        return escaped.rstrip("/")
    return escaped


def _normalize_query(query: str) -> str:
    if not query:
        return ""

    pairs = []
    for key, value in parse_qsl(query, keep_blank_values=True):
        lowered = key.lower()
        if lowered in TRACKING_QUERY_KEYS:
            continue
        if any(lowered.startswith(prefix) for prefix in TRACKING_QUERY_PREFIXES):
            continue
        pairs.append((key, value))

    pairs.sort()
    return urlencode(pairs, doseq=True)
