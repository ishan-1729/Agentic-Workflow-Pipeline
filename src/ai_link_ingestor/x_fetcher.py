"""X/Twitter post fetching and extraction."""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import certifi
from lxml import html

DEFAULT_X_API_BASE_URL = "https://api.x.com/2/tweets"
DEFAULT_X_OEMBED_URL = "https://publish.twitter.com/oembed"
SUPPORTED_X_FETCH_METHODS = {"api", "oembed"}

JsonRequester = Callable[[str, dict[str, str], int], tuple[int, bytes]]


@dataclass(frozen=True)
class XFetchConfig:
    method: str
    bearer_token: str | None
    api_base_url: str
    oembed_url: str


@dataclass(frozen=True)
class XPostContent:
    post_id: str
    original_url: str
    text: str
    author: str | None
    created_at: str | None
    media_urls: list[str]
    final_url: str
    raw_response: bytes
    status_code: int
    quoted_post_id: str | None = None
    quoted_text: str | None = None
    quoted_author: str | None = None
    quoted_created_at: str | None = None


def load_x_fetch_config(environ: dict[str, str] | None = None) -> XFetchConfig:
    """Load X fetch settings from environment variables."""
    env = environ if environ is not None else os.environ
    configured_method = env.get("X_FETCH_METHOD", "").strip().lower()
    bearer_token = env.get("X_BEARER_TOKEN", "").strip() or None

    if configured_method:
        method = configured_method
    else:
        method = "api" if bearer_token else "oembed"

    if method not in SUPPORTED_X_FETCH_METHODS:
        raise ValueError(
            "X_FETCH_METHOD must be one of: "
            + ", ".join(sorted(SUPPORTED_X_FETCH_METHODS))
        )
    if method == "api" and not bearer_token:
        raise ValueError("X_BEARER_TOKEN is required when X_FETCH_METHOD=api")

    return XFetchConfig(
        method=method,
        bearer_token=bearer_token,
        api_base_url=env.get("X_API_BASE_URL", DEFAULT_X_API_BASE_URL).rstrip("/"),
        oembed_url=env.get("X_OEMBED_URL", DEFAULT_X_OEMBED_URL),
    )


def parse_x_post_id(url: str) -> str | None:
    """Extract an X/Twitter post id from supported status URLs."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host not in {"x.com", "twitter.com", "mobile.twitter.com"}:
        return None

    parts = [part for part in parsed.path.split("/") if part]
    for marker in ("status", "statuses"):
        if marker in parts:
            marker_index = parts.index(marker)
            if marker_index + 1 < len(parts):
                candidate = parts[marker_index + 1]
                return candidate if candidate.isdigit() else None
    if len(parts) >= 3 and parts[0] == "i" and parts[1] == "status":
        candidate = parts[2]
        return candidate if candidate.isdigit() else None
    return None


def fetch_x_post(
    url: str,
    cache_dir: Path,
    timeout: int,
    retries: int,
    retry_delay: int,
    config: XFetchConfig | None = None,
    request_json: JsonRequester | None = None,
) -> tuple[XPostContent, Path]:
    """Fetch one X/Twitter post and save its raw response."""
    post_id = parse_x_post_id(url)
    if post_id is None:
        raise ValueError(f"could not extract X post id from URL: {url}")

    settings = config or load_x_fetch_config()
    requester = request_json or _request_json
    content = _with_retries(
        lambda: _fetch_x_post_once(
            url=url,
            post_id=post_id,
            timeout=timeout,
            settings=settings,
            requester=requester,
        ),
        retries=retries,
        retry_delay=retry_delay,
    )
    raw_response_path = _save_raw_response(cache_dir, post_id, content.raw_response)
    return content, raw_response_path


def _fetch_x_post_once(
    url: str,
    post_id: str,
    timeout: int,
    settings: XFetchConfig,
    requester: JsonRequester,
) -> XPostContent:
    if settings.method == "api":
        return _fetch_via_api(
            url=url,
            post_id=post_id,
            timeout=timeout,
            settings=settings,
            requester=requester,
        )
    return _fetch_via_oembed(
        url=url,
        post_id=post_id,
        timeout=timeout,
        settings=settings,
        requester=requester,
    )


def _fetch_via_api(
    url: str,
    post_id: str,
    timeout: int,
    settings: XFetchConfig,
    requester: JsonRequester,
) -> XPostContent:
    params = {
        "tweet.fields": "created_at,text,author_id,attachments,referenced_tweets",
        "expansions": "author_id,attachments.media_keys,referenced_tweets.id,referenced_tweets.id.author_id",
        "user.fields": "username,name",
        "media.fields": "url,preview_image_url,type,variants",
    }
    endpoint = f"{settings.api_base_url}/{post_id}?{urllib.parse.urlencode(params)}"
    status_code, raw = requester(
        endpoint,
        {"Authorization": f"Bearer {settings.bearer_token}"},
        timeout,
    )
    payload = _loads_json(raw)
    data = payload.get("data") or {}
    if not data:
        raise RuntimeError("X API response did not include post data")

    users = {
        user.get("id"): user
        for user in payload.get("includes", {}).get("users", [])
        if isinstance(user, dict)
    }
    author_data = users.get(data.get("author_id"), {})
    author = author_data.get("username") or author_data.get("name")
    quoted = _quoted_post_from_api(data, payload, users)

    return XPostContent(
        post_id=str(data.get("id") or post_id),
        original_url=url,
        text=str(data.get("text") or ""),
        author=str(author) if author else None,
        created_at=data.get("created_at"),
        media_urls=_media_urls_from_api(payload),
        final_url=f"https://x.com/i/status/{post_id}",
        raw_response=raw,
        status_code=status_code,
        quoted_post_id=quoted.get("quoted_post_id"),
        quoted_text=quoted.get("quoted_text"),
        quoted_author=quoted.get("quoted_author"),
        quoted_created_at=quoted.get("quoted_created_at"),
    )


def _fetch_via_oembed(
    url: str,
    post_id: str,
    timeout: int,
    settings: XFetchConfig,
    requester: JsonRequester,
) -> XPostContent:
    params = {"url": url, "omit_script": "true", "dnt": "true"}
    endpoint = f"{settings.oembed_url}?{urllib.parse.urlencode(params)}"
    status_code, raw = requester(endpoint, {}, timeout)
    payload = _loads_json(raw)
    embed_html = str(payload.get("html") or "")
    text = _text_from_oembed_html(embed_html)
    quoted = _quoted_post_from_oembed_html(embed_html)
    author = payload.get("author_name")
    final_url = payload.get("url") or f"https://x.com/i/status/{post_id}"

    if not text:
        raise RuntimeError("X oEmbed response did not include post text")

    return XPostContent(
        post_id=post_id,
        original_url=url,
        text=text,
        author=str(author) if author else None,
        created_at=None,
        media_urls=[],
        final_url=str(final_url),
        raw_response=raw,
        status_code=status_code,
        quoted_post_id=quoted.get("quoted_post_id"),
        quoted_text=quoted.get("quoted_text"),
        quoted_author=quoted.get("quoted_author"),
        quoted_created_at=quoted.get("quoted_created_at"),
    )


def _request_json(
    url: str,
    headers: dict[str, str],
    timeout: int,
) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "ai-link-ingestor/0.1.0",
            **headers,
        },
    )
    try:
        context = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        raise RuntimeError(f"HTTP {exc.code}: {body.decode('utf-8', errors='replace')}") from exc


def _with_retries(
    operation: Callable[[], XPostContent],
    retries: int,
    retry_delay: int,
) -> XPostContent:
    attempts = max(1, retries + 1)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:
            last_error = exc
            if attempt < attempts and retry_delay > 0:
                time.sleep(retry_delay)
    if last_error is None:
        raise RuntimeError("X fetch failed")
    raise last_error


def _loads_json(raw: bytes) -> dict[str, Any]:
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("X response was not a JSON object")
    return payload


def _media_urls_from_api(payload: dict[str, Any]) -> list[str]:
    urls = []
    for media in payload.get("includes", {}).get("media", []):
        if not isinstance(media, dict):
            continue
        for key in ("url", "preview_image_url"):
            value = media.get(key)
            if isinstance(value, str) and value:
                urls.append(value)
        variants = media.get("variants")
        if isinstance(variants, list):
            for variant in variants:
                if isinstance(variant, dict) and isinstance(variant.get("url"), str):
                    urls.append(variant["url"])
    return list(dict.fromkeys(urls))


def _quoted_post_from_api(
    data: dict[str, Any],
    payload: dict[str, Any],
    users: dict[object, dict[str, Any]],
) -> dict[str, str | None]:
    quoted_id = None
    for reference in data.get("referenced_tweets", []) or []:
        if isinstance(reference, dict) and reference.get("type") == "quoted":
            quoted_id = reference.get("id")
            break
    if not quoted_id:
        return {}

    quoted_post = None
    for post in payload.get("includes", {}).get("tweets", []) or []:
        if isinstance(post, dict) and str(post.get("id")) == str(quoted_id):
            quoted_post = post
            break

    if quoted_post is None:
        return {"quoted_post_id": str(quoted_id)}

    author_data = users.get(quoted_post.get("author_id"), {})
    author = author_data.get("username") or author_data.get("name")
    return {
        "quoted_post_id": str(quoted_id),
        "quoted_text": str(quoted_post.get("text") or "") or None,
        "quoted_author": str(author) if author else None,
        "quoted_created_at": quoted_post.get("created_at"),
    }


def _text_from_oembed_html(embed_html: str) -> str:
    if not embed_html:
        return ""
    document = html.fromstring(embed_html)
    paragraphs = document.xpath("//blockquote//p")
    if paragraphs:
        return _clean_text(paragraphs[0].text_content())
    return _clean_text(document.text_content())


def _quoted_post_from_oembed_html(embed_html: str) -> dict[str, str | None]:
    if not embed_html:
        return {}
    document = html.fromstring(embed_html)
    blockquotes = document.xpath("//blockquote")
    if len(blockquotes) < 2:
        return {}

    quoted_blockquote = blockquotes[-1]
    quoted_text = _clean_element_text(quoted_blockquote)
    quoted_url = _last_status_url(quoted_blockquote)
    quoted_id = parse_x_post_id(quoted_url) if quoted_url else None
    quoted_author = _author_from_status_url(quoted_url) if quoted_url else None

    if not quoted_text and not quoted_id:
        return {}
    return {
        "quoted_post_id": quoted_id,
        "quoted_text": quoted_text or None,
        "quoted_author": quoted_author,
        "quoted_created_at": None,
    }


def _last_status_url(element: Any) -> str | None:
    urls = [
        href
        for href in element.xpath(".//a/@href")
        if isinstance(href, str) and parse_x_post_id(href)
    ]
    return urls[-1] if urls else None


def _author_from_status_url(url: str) -> str | None:
    parsed = urlsplit(url)
    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0] not in {"i", "status", "statuses"}:
        return parts[0]
    return None


def _clean_text(value: str) -> str:
    return " ".join(value.split()).strip()


def _clean_element_text(element: Any) -> str:
    return _clean_text(" ".join(element.itertext()))


def _save_raw_response(cache_dir: Path, post_id: str, raw_response: bytes) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"x-post-{post_id}.json"
    path.write_bytes(raw_response)
    return path
