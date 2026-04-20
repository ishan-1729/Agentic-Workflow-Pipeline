"""One-level linked content extraction for X/Twitter posts."""

from __future__ import annotations

import re
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlsplit, urlunsplit

import certifi
from scrapling.fetchers import Fetcher

from .github_fetcher import extract_github_repository_content, parse_github_repository_url
from .url_utils import normalize_and_classify, normalize_url
from .x_fetcher import JsonRequester, XFetchConfig, XPostContent, fetch_x_post, parse_x_post_id

FetchPage = Callable[..., Any]
ExpandUrl = Callable[[str, int], str]

URL_RE = re.compile(r"https?://[^\s<>()\"']+")
TRAILING_PUNCTUATION = ".,;:!?)\u2026"


class PageLike(Protocol):
    url: str
    status: int
    body: bytes

    def css(self, selector: str) -> Any: ...

    def get_all_text(self, **kwargs: object) -> Any: ...


@dataclass(frozen=True)
class LinkedContent:
    url: str
    platform: str
    extracted_text: str
    title: str | None = None
    error_message: str | None = None


def extract_urls(text: str) -> list[str]:
    """Extract HTTP(S) URLs from text, preserving order and deduplicating."""
    seen = set()
    urls = []
    for match in URL_RE.finditer(text or ""):
        url = _trim_tco_url(match.group(0).rstrip(TRAILING_PUNCTUATION))
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def extract_linked_contents(
    text: str,
    cache_dir: Path,
    timeout: int,
    retries: int,
    retry_delay: int,
    exclude_urls: set[str] | None = None,
    fetch_page: FetchPage | None = None,
    expand_url: ExpandUrl | None = None,
    x_config: XFetchConfig | None = None,
    x_request_json: JsonRequester | None = None,
) -> tuple[list[str], list[LinkedContent]]:
    """Extract, expand, classify, and fetch one level of linked content."""
    excluded = {_safe_normalize(url) for url in (exclude_urls or set())}
    expander = expand_url or expand_redirects
    page_fetcher = fetch_page or Fetcher.get

    extracted_links = []
    linked_contents = []
    seen = set()

    for raw_url in extract_urls(text):
        try:
            expanded_url = expander(raw_url, timeout)
            normalized = normalize_url(expanded_url)
        except Exception:
            normalized = raw_url

        if normalized in seen or normalized in excluded:
            continue
        seen.add(normalized)
        extracted_links.append(normalized)
        linked_contents.append(
            _fetch_linked_content(
                url=normalized,
                cache_dir=cache_dir,
                timeout=timeout,
                retries=retries,
                retry_delay=retry_delay,
                fetch_page=page_fetcher,
                x_config=x_config,
                x_request_json=x_request_json,
            )
        )

    return extracted_links, linked_contents


def expand_redirects(url: str, timeout: int) -> str:
    """Resolve URL redirects, including t.co links."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ai-link-ingestor/0.1.0"},
        method="GET",
    )
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            return response.geturl()
    except urllib.error.HTTPError as exc:
        try:
            return exc.geturl() or url
        finally:
            exc.close()


def linked_contents_to_dicts(contents: list[LinkedContent]) -> list[dict[str, str | None]]:
    return [
        {
            "url": content.url,
            "platform": content.platform,
            "extracted_text": content.extracted_text,
            "title": content.title,
            "error_message": content.error_message,
        }
        for content in contents
    ]


def build_combined_context(
    main_text: str,
    quoted_text: str | None,
    linked_contents: list[LinkedContent],
) -> str:
    sections = [f"Main tweet:\n{main_text.strip()}"]
    if quoted_text and quoted_text.strip():
        sections.append(f"Quoted tweet:\n{quoted_text.strip()}")

    linked_sections = []
    for content in linked_contents:
        if not content.extracted_text.strip():
            continue
        title = f"{content.title}\n" if content.title else ""
        linked_sections.append(
            f"URL: {content.url}\nPlatform: {content.platform}\n{title}{content.extracted_text.strip()}"
        )
    if linked_sections:
        sections.append("Linked content:\n" + "\n\n".join(linked_sections))
    return "\n\n".join(sections).strip()


def _fetch_linked_content(
    url: str,
    cache_dir: Path,
    timeout: int,
    retries: int,
    retry_delay: int,
    fetch_page: FetchPage,
    x_config: XFetchConfig | None,
    x_request_json: JsonRequester | None,
) -> LinkedContent:
    try:
        classified = normalize_and_classify(url)
        platform = classified.platform
        if platform == "github" and parse_github_repository_url(classified.normalized_url):
            page = fetch_page(
                classified.normalized_url,
                timeout=timeout,
                retries=retries,
                retry_delay=retry_delay,
                follow_redirects="safe",
            )
            _raise_for_http_error(page)
            content = extract_github_repository_content(page, classified.normalized_url)
            return LinkedContent(
                url=classified.normalized_url,
                platform=platform,
                extracted_text=content.clean_main_text,
                title=content.title,
            )
        if platform == "x" and parse_x_post_id(classified.normalized_url):
            content, _raw_path = fetch_x_post(
                url=classified.normalized_url,
                cache_dir=cache_dir,
                timeout=timeout,
                retries=retries,
                retry_delay=retry_delay,
                config=x_config,
                request_json=x_request_json,
            )
            return LinkedContent(
                url=classified.normalized_url,
                platform=platform,
                extracted_text=_text_from_x(content),
                title=None,
            )

        page = fetch_page(
            classified.normalized_url,
            timeout=timeout,
            retries=retries,
            retry_delay=retry_delay,
            follow_redirects="safe",
        )
        _raise_for_http_error(page)
        return LinkedContent(
            url=classified.normalized_url,
            platform=platform,
            extracted_text=_extract_generic_text(page),
            title=_extract_title(page),
        )
    except Exception as exc:  # noqa: BLE001 - linked content is best effort.
        platform = "web"
        try:
            platform = normalize_and_classify(url).platform
        except Exception:
            pass
        return LinkedContent(
            url=url,
            platform=platform,
            extracted_text="",
            title=None,
            error_message=str(exc)[:500],
        )


def _extract_generic_text(page: PageLike) -> str:
    for selector in ("main", "article", "[role='main']", "body"):
        elements = page.css(selector)
        if len(elements):
            text = _clean_text(str(elements[0].get_all_text(separator="\n", strip=True)))
            if text:
                return text
    return _clean_text(str(page.get_all_text(separator="\n", strip=True)))


def _raise_for_http_error(page: PageLike) -> None:
    status = int(getattr(page, "status", 0) or 0)
    if status >= 400:
        raise RuntimeError(f"HTTP {status}")


def _trim_tco_url(url: str) -> str:
    parsed = urlsplit(url)
    if (parsed.hostname or "").lower() != "t.co":
        return url
    path = parsed.path.lstrip("/")
    if len(path) <= 10:
        return url
    return urlunsplit((parsed.scheme, parsed.netloc, "/" + path[:10], "", ""))


def _extract_title(page: PageLike) -> str | None:
    values = page.css("title::text")
    value = values.get() if hasattr(values, "get") else (values[0] if values else None)
    if value is None:
        return None
    title = _clean_text(str(value))
    return title or None


def _text_from_x(content: XPostContent) -> str:
    if content.quoted_text:
        return f"Main tweet:\n{content.text}\n\nQuoted tweet:\n{content.quoted_text}"
    return content.text


def _safe_normalize(url: str) -> str:
    try:
        return normalize_url(url)
    except Exception:
        return url


def _clean_text(value: str) -> str:
    return " ".join(value.split()).strip()
