"""Read-only inspection helpers for fetched links."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from textwrap import shorten

from .db import connect, init_db

TEXT_PREVIEW_LIMIT = 300


@dataclass(frozen=True)
class FetchInspectionRow:
    link_id: int
    original_url: str
    status: str
    title: str | None
    final_url: str | None
    raw_html_path: str | None
    repo_owner: str | None
    repo_name: str | None
    repo_description: str | None
    raw_text_preview: str
    clean_text_preview: str
    combined_text_preview: str
    combined_context_preview: str
    linked_content_preview: str
    text_preview: str
    quoted_post_id: str | None
    quoted_author: str | None
    quoted_created_at: str | None
    quoted_text_preview: str


def inspect_fetches(
    db_path: Path | str,
    limit: int = 5,
    platform: str | None = None,
) -> list[FetchInspectionRow]:
    """Return the most recent fetched rows from SQLite."""
    if limit < 1:
        raise ValueError("limit must be at least 1")

    init_db(db_path)
    with closing(connect(db_path)) as conn:
        platform_clause = "AND links.platform = ?" if platform is not None else ""
        params: tuple[object, ...] = (
            (platform, limit) if platform is not None else (limit,)
        )
        rows = conn.execute(
            f"""
            SELECT
                links.id AS link_id,
                links.raw_url AS original_url,
                fetch.fetch_status AS status,
                fetch.title AS title,
                fetch.final_url AS final_url,
                fetch.raw_html_path AS raw_html_path,
                fetch.repo_owner AS repo_owner,
                fetch.repo_name AS repo_name,
                fetch.repo_description AS repo_description,
                fetch.main_text AS main_text,
                fetch.clean_main_text AS clean_main_text,
                fetch.combined_text AS combined_text,
                fetch.combined_context AS combined_context,
                fetch.linked_contents_json AS linked_contents_json,
                fetch.quoted_post_id AS quoted_post_id,
                fetch.quoted_author AS quoted_author,
                fetch.quoted_created_at AS quoted_created_at,
                fetch.quoted_text AS quoted_text
            FROM link_fetches AS fetch
            JOIN links ON links.id = fetch.link_id
            WHERE 1 = 1
              {platform_clause}
            ORDER BY
                COALESCE(fetch.fetched_at, fetch.updated_at, fetch.created_at) DESC,
                fetch.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    return [_row_from_sqlite(row) for row in rows]


def format_fetch_rows(rows: list[FetchInspectionRow]) -> str:
    """Format fetched rows as readable terminal output."""
    if not rows:
        return "No fetched rows found."

    blocks = []
    for index, row in enumerate(rows, start=1):
        if row.repo_owner or row.repo_name:
            lines = [
                f"{index}. link_id: {row.link_id}",
                f"   original_url: {_display(row.original_url)}",
                f"   status: {row.status}",
                f"   repo_owner: {_display(row.repo_owner)}",
                f"   repo_name: {_display(row.repo_name)}",
                f"   repo_description: {_display(row.repo_description)}",
                f"   final_url: {_display(row.final_url)}",
                f"   raw_html_path: {_display(row.raw_html_path)}",
                f"   clean_text_preview: {_display(row.clean_text_preview)}",
                f"   combined_text_preview: {_display(row.combined_text_preview)}",
            ]
        else:
            lines = [
                f"{index}. link_id: {row.link_id}",
                f"   original_url: {_display(row.original_url)}",
                f"   status: {row.status}",
                f"   title: {_display(row.title)}",
                f"   final_url: {_display(row.final_url)}",
                f"   raw_html_path: {_display(row.raw_html_path)}",
                f"   raw_text_preview: {_display(row.raw_text_preview)}",
                f"   clean_text_preview: {_display(row.clean_text_preview)}",
                f"   combined_text_preview: {_display(row.combined_text_preview)}",
                f"   combined_context_preview: {_display(row.combined_context_preview)}",
            ]
            if row.linked_content_preview:
                lines.append(f"   linked_content_preview: {_display(row.linked_content_preview)}")
            if row.quoted_post_id or row.quoted_text_preview:
                lines.extend(_quoted_lines(row))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _row_from_sqlite(row: sqlite3.Row) -> FetchInspectionRow:
    return FetchInspectionRow(
        link_id=int(row["link_id"]),
        original_url=str(row["original_url"]),
        status=str(row["status"]),
        title=_optional_str(row["title"]),
        final_url=_optional_str(row["final_url"]),
        raw_html_path=_optional_str(row["raw_html_path"]),
        repo_owner=_optional_str(row["repo_owner"]),
        repo_name=_optional_str(row["repo_name"]),
        repo_description=_optional_str(row["repo_description"]),
        raw_text_preview=_preview(row["main_text"]),
        clean_text_preview=_preview(row["clean_main_text"]),
        combined_text_preview=_preview(row["combined_text"]),
        combined_context_preview=_preview(row["combined_context"]),
        linked_content_preview=_linked_content_preview(row["linked_contents_json"]),
        text_preview=_preview(
            row["combined_context"]
            or row["combined_text"]
            or row["clean_main_text"]
            or row["main_text"]
        ),
        quoted_post_id=_optional_str(row["quoted_post_id"]),
        quoted_author=_optional_str(row["quoted_author"]),
        quoted_created_at=_optional_str(row["quoted_created_at"]),
        quoted_text_preview=_preview(row["quoted_text"]),
    )


def _format_repo(row: FetchInspectionRow) -> str | None:
    if row.repo_owner and row.repo_name:
        return f"{row.repo_owner}/{row.repo_name}"
    return None


def _quoted_lines(row: FetchInspectionRow) -> list[str]:
    return [
        f"   quoted_post_id: {_display(row.quoted_post_id)}",
        f"   quoted_author: {_display(row.quoted_author)}",
        f"   quoted_created_at: {_display(row.quoted_created_at)}",
        f"   quoted_text_preview: {_display(row.quoted_text_preview)}",
    ]


def _linked_content_preview(value: object) -> str:
    if not value:
        return ""
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError):
        return ""
    if not isinstance(parsed, list):
        return ""

    snippets = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        url = item.get("url") or ""
        title = item.get("title") or ""
        text = item.get("extracted_text") or ""
        snippet = " ".join(part for part in (str(url), str(title), str(text)) if part)
        if snippet:
            snippets.append(snippet)
    return _preview(" | ".join(snippets))


def _preview(value: object) -> str:
    if value is None:
        return ""
    collapsed = " ".join(str(value).split())
    return shorten(collapsed, width=TEXT_PREVIEW_LIMIT, placeholder="...")


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    return str(value)


def _display(value: str | None) -> str:
    if value is None or value == "":
        return "-"
    return value
