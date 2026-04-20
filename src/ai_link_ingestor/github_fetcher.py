"""GitHub repository page detection and extraction."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from lxml import html

_RESERVED_GITHUB_PATHS = {
    "about",
    "apps",
    "collections",
    "customer-stories",
    "events",
    "explore",
    "features",
    "issues",
    "login",
    "marketplace",
    "new",
    "notifications",
    "orgs",
    "organizations",
    "pricing",
    "pulls",
    "readme",
    "search",
    "settings",
    "signup",
    "sponsors",
    "topics",
    "trending",
}
_WHITESPACE = re.compile(r"[ \t\r\f\v]+")
_GITHUB_TITLE_SUFFIX = " · GitHub"
_NOISE_EXACT = {
    "notifications",
    "fork",
    "star",
    "stars",
    "issues",
    "pull requests",
    "actions",
    "projects",
    "security",
    "security and quality",
    "insights",
    "additional navigation options",
    "branches",
    "tags",
    "code",
}
_NOISE_PHRASES = (
    "you must be signed in to change notification settings",
    "additional navigation options",
    "security and quality",
    "there was an error while loading",
    "please reload this page",
    "code issues pull requests actions projects",
    "issues pull requests actions projects security",
    "fork star code issues pull requests",
)
GITHUB_NOISE_TERMS = (
    "notifications",
    "fork",
    "issues",
    "pull requests",
    "actions",
    "projects",
    "security and quality",
    "insights",
    "additional navigation options",
    "branches",
    "tags",
    "you must be signed in to change notification settings",
    "there was an error while loading",
    "please reload this page",
)


@dataclass(frozen=True)
class GitHubRepositoryRef:
    owner: str
    name: str


@dataclass(frozen=True)
class GitHubRepositoryContent:
    final_url: str
    status_code: int
    raw_html: bytes
    title: str | None
    canonical_url: str | None
    image_urls: list[str]
    repo_owner: str
    repo_name: str
    repo_description: str | None
    main_text: str
    clean_main_text: str


def parse_github_repository_url(url: str) -> GitHubRepositoryRef | None:
    """Return owner/name for GitHub repository URLs."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host != "github.com":
        return None

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        return None
    if parts[0].lower() in _RESERVED_GITHUB_PATHS:
        return None

    return GitHubRepositoryRef(owner=parts[0], name=parts[1].removesuffix(".git"))


def extract_github_repository_content(
    page: Any,
    requested_url: str,
) -> GitHubRepositoryContent:
    """Extract cleaner repository fields from a GitHub repository page."""
    status_code = int(getattr(page, "status", 0) or 0)
    if status_code >= 400:
        raise RuntimeError(f"HTTP {status_code}")

    final_url = str(getattr(page, "url", "") or requested_url)
    repo = (
        _repo_from_meta(page)
        or parse_github_repository_url(final_url)
        or parse_github_repository_url(requested_url)
    )
    if repo is None:
        raise ValueError("not a GitHub repository page")

    title = _clean_github_title(_first_text(page.css("title::text")))
    canonical_url = _first_url(
        page,
        page.xpath(
            "//link[contains(translate(@rel, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
            "'abcdefghijklmnopqrstuvwxyz'), 'canonical')]/@href"
        ),
    )
    description = _extract_description(page, repo)
    readme_text = clean_github_text(_extract_readme_text(page))
    overview_text = clean_github_text(_extract_repository_overview(page))
    clean_main_text = _build_clean_repository_text(
        description=description,
        readme_text=readme_text,
        overview_text=overview_text,
    )
    if not clean_main_text:
        raise ValueError("GitHub repository content was not found")

    return GitHubRepositoryContent(
        final_url=final_url,
        status_code=status_code,
        raw_html=_ensure_bytes(getattr(page, "body", b"")),
        title=title,
        canonical_url=canonical_url,
        image_urls=_extract_image_urls(page),
        repo_owner=repo.owner,
        repo_name=repo.name,
        repo_description=description,
        main_text=clean_main_text,
        clean_main_text=clean_main_text,
    )


def _repo_from_meta(page: Any) -> GitHubRepositoryRef | None:
    repo_name = _first_text(
        page.css("meta[name='octolytics-dimension-repository_nwo']::attr(content)")
    )
    if not repo_name or "/" not in repo_name:
        return None
    owner, name = repo_name.split("/", 1)
    if not owner or not name:
        return None
    return GitHubRepositoryRef(owner=owner, name=name)


def _extract_description(
    page: Any,
    repo: GitHubRepositoryRef,
) -> str | None:
    for selector in (
        "meta[name='description']::attr(content)",
        "meta[property='og:description']::attr(content)",
    ):
        description = _first_text(page.css(selector))
        if description:
            suffix = f" - {repo.owner}/{repo.name}"
            if description.endswith(suffix):
                description = description[: -len(suffix)]
            return description.strip() or None
    return None


def _extract_readme_text(page: Any) -> str:
    for script_text in _all_values(
        page.css("script[type='application/json'][data-target='react-app.embeddedData']::text")
    ):
        text = _readme_text_from_embedded_json(script_text)
        if text:
            return text

    for selector in (
        "article.markdown-body",
        ".markdown-body",
        "[itemprop='text']",
    ):
        elements = page.css(selector)
        if len(elements):
            text = _clean_text(str(elements[0].get_all_text(separator="\n", strip=True)))
            if text:
                return text
    return ""


def _readme_text_from_embedded_json(script_text: str) -> str:
    try:
        payload = json.loads(script_text)
    except json.JSONDecodeError:
        return ""

    route = payload.get("payload", {}).get("codeViewRepoRoute", {})
    overview_files = route.get("overview", {}).get("overviewFiles", [])
    if not isinstance(overview_files, list):
        return ""

    for file_data in overview_files:
        if not isinstance(file_data, dict):
            continue
        if file_data.get("preferredFileType") != "readme":
            continue
        rich_text = file_data.get("richText")
        if not isinstance(rich_text, str) or not rich_text:
            continue
        return _clean_text(html.fromstring(rich_text).text_content())
    return ""


def _extract_repository_overview(page: Any) -> str:
    names = []
    for selector in (
        "a[aria-label$=', (File)']::attr(title)",
        "a[aria-label$=', (Directory)']::attr(title)",
    ):
        names.extend(_all_values(page.css(selector)))
    names = [name for name in names if name]
    if names:
        return "Repository files:\n" + "\n".join(dict.fromkeys(names))
    return ""


def _build_clean_repository_text(
    description: str | None,
    readme_text: str,
    overview_text: str,
) -> str:
    sections = []
    if description:
        sections.append(f"Repository description:\n{description.strip()}")
    if readme_text:
        sections.append(f"README:\n{readme_text}")
    elif overview_text:
        sections.append(overview_text)
    return "\n\n".join(section for section in sections if section.strip()).strip()


def clean_github_text(value: str) -> str:
    """Remove common GitHub page chrome from extracted repository text."""
    if not value:
        return ""

    kept_lines = []
    for line in value.splitlines():
        cleaned = _WHITESPACE.sub(" ", line).strip()
        if not cleaned or _is_github_noise_line(cleaned):
            continue
        kept_lines.append(cleaned)
    return "\n".join(kept_lines).strip()


def _is_github_noise_line(line: str) -> bool:
    normalized = line.casefold()
    normalized = _WHITESPACE.sub(" ", normalized).strip()
    if normalized in _NOISE_EXACT:
        return True
    if any(phrase in normalized for phrase in _NOISE_PHRASES):
        return True
    if normalized.startswith("fork ") and " star" in normalized:
        return True
    if normalized.startswith("branches ") or normalized.startswith("tags "):
        return True
    if normalized.endswith(" public") and " / " in normalized:
        return True

    noise_hits = sum(1 for phrase in _NOISE_EXACT if phrase in normalized)
    return noise_hits >= 4


def _extract_image_urls(page: Any) -> list[str]:
    urls = []
    for selector in (
        "meta[property='og:image']::attr(content)",
        "meta[name='twitter:image']::attr(content)",
    ):
        urls.extend(_all_values(page.css(selector)))
    return list(dict.fromkeys(url for url in urls if url))


def _clean_github_title(title: str | None) -> str | None:
    if not title:
        return None
    if title.endswith(_GITHUB_TITLE_SUFFIX):
        title = title[: -len(_GITHUB_TITLE_SUFFIX)]
    return title.strip() or None


def _first_text(values: Any) -> str | None:
    value = _first_value(values)
    if value is None:
        return None
    cleaned = _clean_text(str(value))
    return cleaned or None


def _first_url(page: Any, values: Any) -> str | None:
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
    return "\n".join(lines).strip()


def _ensure_bytes(value: bytes | str) -> bytes:
    if isinstance(value, bytes):
        return value
    return value.encode("utf-8")
