"""Generic non-X web fetching and extraction."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from scrapling.fetchers import Fetcher

from .db import connect, init_db
from .github_fetcher import (
    GitHubRepositoryContent,
    extract_github_repository_content,
    parse_github_repository_url,
)
from .linked_content import (
    ExpandUrl,
    LinkedContent,
    build_combined_context,
    extract_linked_contents,
    linked_contents_to_dicts,
)
from .x_fetcher import (
    JsonRequester,
    XFetchConfig,
    XPostContent,
    fetch_x_post,
)

FetchPage = Callable[..., Any]

_WHITESPACE = re.compile(r"[ \t\r\f\v]+")
_MANY_NEWLINES = re.compile(r"\n{3,}")


class ScraplingPage(Protocol):
    url: str
    status: int
    body: bytes

    def css(self, selector: str) -> Any: ...

    def xpath(self, selector: str) -> Any: ...

    def get_all_text(
        self,
        separator: str = "\n",
        strip: bool = False,
        ignore_tags: tuple[str, ...] = ("script", "style"),
        valid_values: bool = True,
    ) -> Any: ...

    def urljoin(self, relative_url: str) -> str: ...


@dataclass(frozen=True)
class LinkCandidate:
    id: int
    normalized_url: str
    platform: str


@dataclass(frozen=True)
class FetchedContent:
    final_url: str
    status_code: int
    raw_html: bytes
    title: str | None
    canonical_url: str | None
    main_text: str
    image_urls: list[str]
    clean_main_text: str | None = None
    combined_text: str | None = None
    repo_owner: str | None = None
    repo_name: str | None = None
    repo_description: str | None = None
    x_post_id: str | None = None
    x_original_url: str | None = None
    x_author: str | None = None
    x_created_at: str | None = None
    x_media_urls: list[str] | None = None
    quoted_post_id: str | None = None
    quoted_text: str | None = None
    quoted_author: str | None = None
    quoted_created_at: str | None = None
    extracted_links: list[str] | None = None
    linked_contents: list[LinkedContent] | None = None
    combined_context: str | None = None
    raw_response_path: str | None = None


@dataclass(frozen=True)
class LinkFetchResult:
    link_id: int
    url: str
    status: str
    error: str | None = None


@dataclass(frozen=True)
class FetchSummary:
    db_path: Path
    cache_dir: Path
    selected: int
    succeeded: int
    failed: int
    skipped: int
    results: list[LinkFetchResult]


def fetch_non_x_links(
    db_path: Path | str,
    cache_dir: Path | str,
    limit: int | None = None,
    platform: str | None = None,
    retry_failed: bool = False,
    refresh: bool = False,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
    fetch_page: FetchPage | None = None,
    x_config: XFetchConfig | None = None,
    x_request_json: JsonRequester | None = None,
    expand_url: ExpandUrl | None = None,
    link_ids: list[int] | None = None,
) -> FetchSummary:
    """Fetch pending links and persist extracted content."""
    database = Path(db_path)
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    init_db(database)

    results: list[LinkFetchResult] = []
    selected = 0
    succeeded = 0
    failed = 0

    fetch = fetch_page or Fetcher.get

    with closing(connect(database)) as conn, conn:
        candidates = _select_non_x_candidates(
            conn,
            limit=limit,
            platform=platform,
            retry_failed=retry_failed,
            refresh=refresh,
            link_ids=link_ids,
        )
        selected = len(candidates)

        for candidate in candidates:
            try:
                if candidate.platform == "x":
                    x_content, raw_response_path = fetch_x_post(
                        url=candidate.normalized_url,
                        cache_dir=cache,
                        timeout=timeout,
                        retries=retries,
                        retry_delay=retry_delay,
                        config=x_config,
                        request_json=x_request_json,
                    )
                    content = _content_from_x(
                        content=x_content,
                        raw_response_path=raw_response_path,
                        cache_dir=cache,
                        timeout=timeout,
                        retries=retries,
                        retry_delay=retry_delay,
                        fetch_page=fetch,
                        x_config=x_config,
                        x_request_json=x_request_json,
                        expand_url=expand_url,
                    )
                    raw_html_path = raw_response_path
                else:
                    page = fetch(
                        candidate.normalized_url,
                        timeout=timeout,
                        retries=retries,
                        retry_delay=retry_delay,
                        follow_redirects="safe",
                    )
                    content = extract_routed_content(page, candidate)
                    raw_html_path = _save_raw_html(cache, candidate, content.raw_html)
                _record_success(conn, candidate, content, raw_html_path)
                succeeded += 1
                results.append(
                    LinkFetchResult(
                        link_id=candidate.id,
                        url=candidate.normalized_url,
                        status="success",
                    )
                )
            except Exception as exc:  # noqa: BLE001 - per-link resilience is intentional.
                message = _clean_error_message(exc)
                _record_failure(conn, candidate, message)
                failed += 1
                results.append(
                    LinkFetchResult(
                        link_id=candidate.id,
                        url=candidate.normalized_url,
                        status="failed",
                        error=message,
                    )
                )

    return FetchSummary(
        db_path=database,
        cache_dir=cache,
        selected=selected,
        succeeded=succeeded,
        failed=failed,
        skipped=0,
        results=results,
    )


def extract_content(page: ScraplingPage) -> FetchedContent:
    """Extract normalized page content from a Scrapling response."""
    status_code = int(getattr(page, "status", 0) or 0)
    if status_code >= 400:
        raise RuntimeError(f"HTTP {status_code}")

    final_url = str(getattr(page, "url", "") or "")
    raw_html = _ensure_bytes(getattr(page, "body", b""))

    title = _first_text(page.css("title::text"))
    canonical_url = _first_url(
        page,
        page.xpath(
            "//link[contains(translate(@rel, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
            "'abcdefghijklmnopqrstuvwxyz'), 'canonical')]/@href"
        ),
    )
    main_text = _extract_main_text(page)
    image_urls = _extract_image_urls(page)

    return FetchedContent(
        final_url=final_url,
        status_code=status_code,
        raw_html=raw_html,
        title=title,
        canonical_url=canonical_url,
        main_text=main_text,
        clean_main_text=main_text,
        image_urls=image_urls,
    )


def extract_routed_content(
    page: ScraplingPage,
    candidate: LinkCandidate,
) -> FetchedContent:
    """Use platform-specific extraction when available, with generic fallback."""
    if (
        candidate.platform == "github"
        and parse_github_repository_url(candidate.normalized_url) is not None
    ):
        try:
            github_content = extract_github_repository_content(
                page,
                requested_url=candidate.normalized_url,
            )
            return _content_from_github(github_content)
        except Exception:
            generic_content = extract_content(page)
            return FetchedContent(
                final_url=generic_content.final_url,
                status_code=generic_content.status_code,
                raw_html=generic_content.raw_html,
                title=generic_content.title,
                canonical_url=generic_content.canonical_url,
                main_text=generic_content.main_text,
                clean_main_text=_fallback_clean_github_text(generic_content),
                image_urls=generic_content.image_urls,
            )

    return extract_content(page)


def _select_non_x_candidates(
    conn: sqlite3.Connection,
    limit: int | None,
    platform: str | None,
    retry_failed: bool,
    refresh: bool,
    link_ids: list[int] | None = None,
) -> list[LinkCandidate]:
    retry_clause = "OR fetch.fetch_status = 'failed'" if retry_failed else ""
    fetch_filter = "1 = 1" if refresh else f"(fetch.link_id IS NULL {retry_clause})"
    platform_clause = "AND links.platform = ?" if platform is not None else ""
    ids_clause = ""
    limit_clause = "LIMIT ?" if limit is not None else ""
    parameters: list[str | int] = []
    if platform is not None:
        parameters.append(platform)
    if link_ids is not None:
        if link_ids:
            placeholders = ", ".join("?" for _ in link_ids)
            ids_clause = f"AND links.id IN ({placeholders})"
            parameters.extend(link_ids)
        else:
            ids_clause = "AND 0 = 1"
    if limit is not None:
        parameters.append(limit)

    rows = conn.execute(
        f"""
        SELECT links.id, links.normalized_url, links.platform
        FROM links
        LEFT JOIN link_fetches AS fetch ON fetch.link_id = links.id
        WHERE 1 = 1
          {platform_clause}
          {ids_clause}
          AND {fetch_filter}
        ORDER BY links.id
        {limit_clause}
        """,
        tuple(parameters),
    ).fetchall()
    return [
        LinkCandidate(
            id=int(row["id"]),
            normalized_url=str(row["normalized_url"]),
            platform=str(row["platform"]),
        )
        for row in rows
    ]


def _save_raw_html(
    cache_dir: Path,
    candidate: LinkCandidate,
    raw_html: bytes,
) -> Path:
    digest = hashlib.sha256(candidate.normalized_url.encode("utf-8")).hexdigest()[:16]
    path = cache_dir / f"link-{candidate.id}-{digest}.html"
    path.write_bytes(raw_html)
    return path


def _record_success(
    conn: sqlite3.Connection,
    candidate: LinkCandidate,
    content: FetchedContent,
    raw_html_path: Path | None,
) -> None:
    conn.execute(
        """
        INSERT INTO link_fetches (
            link_id,
            final_url,
            canonical_url,
            title,
            main_text,
            clean_main_text,
            combined_text,
            extracted_links_json,
            linked_contents_json,
            combined_context,
            image_urls_json,
            repo_owner,
            repo_name,
            repo_description,
            x_post_id,
            x_original_url,
            x_author,
            x_created_at,
            x_media_urls_json,
            quoted_post_id,
            quoted_text,
            quoted_author,
            quoted_created_at,
            raw_response_path,
            raw_html_path,
            status_code,
            fetch_status,
            error_message,
            attempt_count,
            fetched_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'success', NULL, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        ON CONFLICT(link_id) DO UPDATE SET
            final_url = excluded.final_url,
            canonical_url = excluded.canonical_url,
            title = excluded.title,
            main_text = excluded.main_text,
            clean_main_text = excluded.clean_main_text,
            combined_text = excluded.combined_text,
            extracted_links_json = excluded.extracted_links_json,
            linked_contents_json = excluded.linked_contents_json,
            combined_context = excluded.combined_context,
            image_urls_json = excluded.image_urls_json,
            repo_owner = excluded.repo_owner,
            repo_name = excluded.repo_name,
            repo_description = excluded.repo_description,
            x_post_id = excluded.x_post_id,
            x_original_url = excluded.x_original_url,
            x_author = excluded.x_author,
            x_created_at = excluded.x_created_at,
            x_media_urls_json = excluded.x_media_urls_json,
            quoted_post_id = excluded.quoted_post_id,
            quoted_text = excluded.quoted_text,
            quoted_author = excluded.quoted_author,
            quoted_created_at = excluded.quoted_created_at,
            raw_response_path = excluded.raw_response_path,
            raw_html_path = excluded.raw_html_path,
            status_code = excluded.status_code,
            fetch_status = 'success',
            error_message = NULL,
            attempt_count = link_fetches.attempt_count + 1,
            fetched_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            candidate.id,
            content.final_url,
            content.canonical_url,
            content.title,
            content.main_text,
            content.clean_main_text or content.main_text,
            content.combined_text or content.clean_main_text or content.main_text,
            json.dumps(content.extracted_links or []),
            json.dumps(linked_contents_to_dicts(content.linked_contents or [])),
            content.combined_context or content.combined_text or content.clean_main_text or content.main_text,
            json.dumps(content.image_urls),
            content.repo_owner,
            content.repo_name,
            content.repo_description,
            content.x_post_id,
            content.x_original_url,
            content.x_author,
            content.x_created_at,
            json.dumps(content.x_media_urls or []),
            content.quoted_post_id,
            content.quoted_text,
            content.quoted_author,
            content.quoted_created_at,
            content.raw_response_path,
            str(raw_html_path) if raw_html_path is not None else None,
            content.status_code,
        ),
    )


def _content_from_github(content: GitHubRepositoryContent) -> FetchedContent:
    return FetchedContent(
        final_url=content.final_url,
        status_code=content.status_code,
        raw_html=content.raw_html,
        title=content.title,
        canonical_url=content.canonical_url,
        main_text=content.main_text,
        clean_main_text=content.clean_main_text,
        combined_text=content.clean_main_text,
        image_urls=content.image_urls,
        repo_owner=content.repo_owner,
        repo_name=content.repo_name,
        repo_description=content.repo_description,
    )


def _content_from_x(
    content: XPostContent,
    raw_response_path: Path,
    cache_dir: Path,
    timeout: int,
    retries: int,
    retry_delay: int,
    fetch_page: FetchPage,
    x_config: XFetchConfig | None,
    x_request_json: JsonRequester | None,
    expand_url: ExpandUrl | None,
) -> FetchedContent:
    link_source_text = "\n".join(
        part for part in (content.text, content.quoted_text or "") if part
    )
    extracted_links, linked_contents = extract_linked_contents(
        text=link_source_text,
        cache_dir=cache_dir,
        timeout=timeout,
        retries=retries,
        retry_delay=retry_delay,
        exclude_urls={content.original_url, content.final_url},
        fetch_page=fetch_page,
        expand_url=expand_url,
        x_config=x_config,
        x_request_json=x_request_json,
    )
    combined_text = _combined_x_text(content)
    return FetchedContent(
        final_url=content.final_url,
        status_code=content.status_code,
        raw_html=b"",
        title=None,
        canonical_url=None,
        main_text=content.text,
        clean_main_text=content.text,
        combined_text=combined_text,
        image_urls=content.media_urls,
        x_post_id=content.post_id,
        x_original_url=content.original_url,
        x_author=content.author,
        x_created_at=content.created_at,
        x_media_urls=content.media_urls,
        quoted_post_id=content.quoted_post_id,
        quoted_text=content.quoted_text,
        quoted_author=content.quoted_author,
        quoted_created_at=content.quoted_created_at,
        extracted_links=extracted_links,
        linked_contents=linked_contents,
        combined_context=build_combined_context(
            main_text=content.text,
            quoted_text=content.quoted_text,
            linked_contents=linked_contents,
        ),
        raw_response_path=str(raw_response_path),
    )


def _combined_x_text(content: XPostContent) -> str:
    main_text = content.text.strip()
    quoted_text = (content.quoted_text or "").strip()
    if quoted_text:
        return f"Main tweet:\n{main_text}\n\nQuoted tweet:\n{quoted_text}".strip()
    return main_text


def _fallback_clean_github_text(content: FetchedContent) -> str:
    from .github_fetcher import clean_github_text

    cleaned = clean_github_text(content.main_text)
    if cleaned:
        return cleaned
    fallback_parts = [part for part in (content.title, content.canonical_url) if part]
    return "\n".join(fallback_parts)


def _record_failure(
    conn: sqlite3.Connection,
    candidate: LinkCandidate,
    error_message: str,
) -> None:
    conn.execute(
        """
        INSERT INTO link_fetches (
            link_id,
            fetch_status,
            error_message,
            attempt_count,
            updated_at
        )
        VALUES (?, 'failed', ?, 1, CURRENT_TIMESTAMP)
        ON CONFLICT(link_id) DO UPDATE SET
            fetch_status = 'failed',
            error_message = excluded.error_message,
            attempt_count = link_fetches.attempt_count + 1,
            updated_at = CURRENT_TIMESTAMP
        """,
        (candidate.id, error_message),
    )


def _extract_main_text(page: ScraplingPage) -> str:
    for selector in ("main", "article", "[role='main']", "body"):
        elements = page.css(selector)
        if len(elements):
            text = _clean_text(str(elements[0].get_all_text(separator="\n", strip=True)))
            if text:
                return text
    return _clean_text(str(page.get_all_text(separator="\n", strip=True)))


def _extract_image_urls(page: ScraplingPage) -> list[str]:
    values: list[str] = []
    for selector in (
        "img::attr(src)",
        "img::attr(data-src)",
        "meta[property='og:image']::attr(content)",
        "meta[name='twitter:image']::attr(content)",
    ):
        values.extend(_all_values(page.css(selector)))

    for srcset in _all_values(page.css("source::attr(srcset)")):
        values.extend(_parse_srcset(srcset))

    urls: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not value or value.startswith("data:"):
            continue
        absolute = page.urljoin(value)
        if absolute not in seen:
            seen.add(absolute)
            urls.append(absolute)
    return urls


def _parse_srcset(srcset: str) -> list[str]:
    urls = []
    for candidate in srcset.split(","):
        value = candidate.strip().split(" ", 1)[0]
        if value:
            urls.append(value)
    return urls


def _first_text(values: Any) -> str | None:
    value = _first_value(values)
    if value is None:
        return None
    cleaned = _clean_text(str(value))
    return cleaned or None


def _first_url(page: ScraplingPage, values: Any) -> str | None:
    value = _first_value(values)
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    return page.urljoin(cleaned)


def _first_value(values: Any) -> Any | None:
    if hasattr(values, "get"):
        return values.get()
    if values:
        return values[0]
    return None


def _all_values(values: Any) -> list[str]:
    if hasattr(values, "getall"):
        return [str(value).strip() for value in values.getall()]
    return [str(value).strip() for value in values]


def _clean_text(value: str) -> str:
    lines = []
    for line in value.splitlines():
        cleaned = _WHITESPACE.sub(" ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return _MANY_NEWLINES.sub("\n\n", "\n".join(lines)).strip()


def _ensure_bytes(value: bytes | str) -> bytes:
    if isinstance(value, bytes):
        return value
    return value.encode("utf-8")


def _clean_error_message(exc: Exception) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    return message[:1000]
