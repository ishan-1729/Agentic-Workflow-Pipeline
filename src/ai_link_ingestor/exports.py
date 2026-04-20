"""Dataset export helpers."""

from __future__ import annotations

import json
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .db import connect, init_db

DEFAULT_EXPORT_DIR = Path("data/exports")


@dataclass(frozen=True)
class ExportResult:
    output_path: Path
    records_exported: int


def export_jsonl(
    db_path: Path | str,
    output_path: Path | str | None = None,
) -> ExportResult:
    """Export all fetched records to JSONL."""
    destination = Path(output_path) if output_path is not None else DEFAULT_EXPORT_DIR / "links.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    records = list(fetch_export_records(db_path))

    with destination.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")

    return ExportResult(output_path=destination, records_exported=len(records))


def export_markdown(
    db_path: Path | str,
    output_path: Path | str | None = None,
) -> ExportResult:
    """Export all fetched records to Markdown."""
    destination = Path(output_path) if output_path is not None else DEFAULT_EXPORT_DIR / "links.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    records = list(fetch_export_records(db_path))

    with destination.open("w", encoding="utf-8") as handle:
        handle.write("# Exported Links\n\n")
        handle.write(f"Total records: {len(records)}\n\n")
        for record in records:
            handle.write(_record_to_markdown(record))
            handle.write("\n")

    return ExportResult(output_path=destination, records_exported=len(records))


def export_github_jsonl(
    db_path: Path | str,
    output_path: Path | str | None = None,
) -> ExportResult:
    """Export meaningful GitHub repository content only."""
    destination = (
        Path(output_path)
        if output_path is not None
        else DEFAULT_EXPORT_DIR / "github_repos.jsonl"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    records = [
        _github_record(record)
        for record in fetch_export_records(db_path)
        if record.get("platform") == "github"
    ]

    with destination.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")

    return ExportResult(output_path=destination, records_exported=len(records))


def fetch_export_records(db_path: Path | str) -> Iterable[dict[str, Any]]:
    """Read all fetched records from SQLite using the export schema."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT
                links.id AS link_id,
                links.raw_url AS original_url,
                links.platform AS platform,
                fetch.fetch_status AS status,
                fetch.title AS title,
                fetch.final_url AS final_url,
                fetch.main_text AS text_content,
                fetch.clean_main_text AS clean_main_text,
                fetch.combined_text AS combined_text,
                fetch.extracted_links_json AS extracted_links_json,
                fetch.linked_contents_json AS linked_contents_json,
                fetch.combined_context AS combined_context,
                fetch.raw_html_path AS raw_html_path,
                fetch.raw_response_path AS raw_response_path,
                fetch.repo_owner AS repo_owner,
                fetch.repo_name AS repo_name,
                fetch.repo_description AS repo_description,
                fetch.x_post_id AS x_post_id,
                fetch.x_author AS x_author,
                fetch.x_created_at AS x_created_at,
                fetch.x_media_urls_json AS x_media_urls_json,
                fetch.quoted_post_id AS quoted_post_id,
                fetch.quoted_text AS quoted_text,
                fetch.quoted_author AS quoted_author,
                fetch.quoted_created_at AS quoted_created_at
            FROM link_fetches AS fetch
            JOIN links ON links.id = fetch.link_id
            ORDER BY links.id
            """
        ).fetchall()

    for row in rows:
        text_content = row["text_content"]
        clean_main_text = row["clean_main_text"]
        if row["platform"] == "github":
            text_content = clean_main_text or ""

        yield {
            "link_id": int(row["link_id"]),
            "original_url": row["original_url"],
            "platform": row["platform"],
            "status": row["status"],
            "title": row["title"],
            "final_url": row["final_url"],
            "text_content": text_content,
            "clean_main_text": clean_main_text,
            "combined_text": row["combined_text"],
            "extracted_links_json": _json_array_or_empty(row["extracted_links_json"]),
            "linked_contents_json": _json_array_or_empty(row["linked_contents_json"]),
            "combined_context": row["combined_context"],
            "raw_html_path": row["raw_html_path"],
            "raw_response_path": row["raw_response_path"],
            "repo_owner": row["repo_owner"],
            "repo_name": row["repo_name"],
            "repo_description": row["repo_description"],
            "x_post_id": row["x_post_id"],
            "x_author": row["x_author"],
            "x_created_at": row["x_created_at"],
            "x_media_urls_json": _json_array_or_empty(row["x_media_urls_json"]),
            "quoted_post_id": row["quoted_post_id"],
            "quoted_text": row["quoted_text"],
            "quoted_author": row["quoted_author"],
            "quoted_created_at": row["quoted_created_at"],
        }


def _record_to_markdown(record: dict[str, Any]) -> str:
    lines = [
        f"## Link {record['link_id']}: {_display(record['platform'])}",
        "",
        f"- original_url: {_display(record['original_url'])}",
        f"- status: {_display(record['status'])}",
        f"- title: {_display(record['title'])}",
        f"- final_url: {_display(record['final_url'])}",
        f"- clean_main_text_length: {len(_display(record.get('clean_main_text')))}",
        f"- combined_text_length: {len(_display(record.get('combined_text')))}",
        f"- combined_context_length: {len(_display(record.get('combined_context')))}",
        f"- raw_html_path: {_display(record['raw_html_path'])}",
        f"- raw_response_path: {_display(record['raw_response_path'])}",
    ]

    if record.get("repo_owner") or record.get("repo_name") or record.get("repo_description"):
        lines.extend(
            [
                f"- repo_owner: {_display(record['repo_owner'])}",
                f"- repo_name: {_display(record['repo_name'])}",
                f"- repo_description: {_display(record['repo_description'])}",
            ]
        )

    if (
        record.get("x_post_id")
        or record.get("x_author")
        or record.get("x_created_at")
        or record.get("x_media_urls_json")
        or record.get("quoted_post_id")
        or record.get("quoted_text")
    ):
        lines.extend(
            [
                f"- x_post_id: {_display(record['x_post_id'])}",
                f"- x_author: {_display(record['x_author'])}",
                f"- x_created_at: {_display(record['x_created_at'])}",
                "- x_media_urls_json: "
                + json.dumps(record["x_media_urls_json"], ensure_ascii=False),
                f"- quoted_post_id: {_display(record.get('quoted_post_id'))}",
                f"- quoted_author: {_display(record.get('quoted_author'))}",
                f"- quoted_created_at: {_display(record.get('quoted_created_at'))}",
            ]
        )
        if record.get("quoted_text"):
            lines.extend(["", "Quoted text:", "", "```text", record["quoted_text"], "```"])

    if record.get("linked_contents_json"):
        lines.extend(["", "Linked content:"])
        for linked in record["linked_contents_json"]:
            lines.extend(
                [
                    "",
                    f"- url: {_display(linked.get('url'))}",
                    f"  platform: {_display(linked.get('platform'))}",
                    f"  title: {_display(linked.get('title'))}",
                ]
            )

    text = (
        record.get("combined_context")
        or record.get("combined_text")
        or record.get("clean_main_text")
        or record["text_content"]
    )
    lines.extend(["", "```text", _display(text), "```", ""])
    return "\n".join(lines)


def _github_record(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "link_id": record.get("link_id"),
        "original_url": record.get("original_url"),
        "final_url": record.get("final_url"),
        "status": record.get("status"),
        "title": record.get("title"),
        "repo_owner": record.get("repo_owner"),
        "repo_name": record.get("repo_name"),
        "repo_description": record.get("repo_description"),
        "readme_text": record.get("clean_main_text") or "",
        "raw_html_path": record.get("raw_html_path"),
    }


def _json_array_or_empty(value: object) -> list[Any]:
    if value is None or value == "":
        return []
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _display(value: object) -> str:
    if value is None or value == "":
        return "-"
    return str(value)
