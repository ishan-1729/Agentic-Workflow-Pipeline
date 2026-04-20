"""Semantic document layer backfill and inspection."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from textwrap import shorten
from typing import Any

from .db import connect, init_db

PREVIEW_WIDTH = 220


@dataclass(frozen=True)
class BackfillSummary:
    documents: int
    relations: int
    metadata: int


@dataclass(frozen=True)
class SemanticSummary:
    total_documents: int
    total_relations: int
    total_metadata: int
    total_workflows: int
    documents_by_type: dict[str, int]
    documents_by_platform: dict[str, int]
    relations_by_type: dict[str, int]


def backfill_documents(
    db_path: Path | str,
    link_ids: list[int] | tuple[int, ...] | None = None,
) -> BackfillSummary:
    """Populate semantic documents from operational fetched rows."""
    init_db(db_path)
    with closing(connect(db_path)) as conn, conn:
        before = _semantic_counts(conn)
        ids_clause = ""
        params: list[object] = []
        if link_ids is not None:
            if link_ids:
                placeholders = ", ".join("?" for _link_id in link_ids)
                ids_clause = f"AND links.id IN ({placeholders})"
                params.extend(link_ids)
            else:
                ids_clause = "AND 0 = 1"
        rows = conn.execute(
            f"""
            SELECT
                links.id AS link_id,
                links.raw_url AS original_url,
                links.platform AS platform,
                fetch.id AS fetch_id,
                fetch.final_url AS final_url,
                fetch.canonical_url AS canonical_url,
                fetch.title AS title,
                fetch.main_text AS main_text,
                fetch.clean_main_text AS clean_main_text,
                fetch.combined_text AS combined_text,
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
                fetch.quoted_created_at AS quoted_created_at,
                fetch.extracted_links_json AS extracted_links_json,
                fetch.linked_contents_json AS linked_contents_json,
                fetch.fetch_status AS fetch_status
            FROM links
            JOIN link_fetches AS fetch ON fetch.link_id = links.id
            WHERE fetch.fetch_status = 'success'
              {ids_clause}
            ORDER BY links.id
            """,
            tuple(params),
        ).fetchall()

        for row in rows:
            main_doc_id = _backfill_primary_document(conn, row)
            if main_doc_id and row["platform"] == "x":
                _backfill_quoted_tweet(conn, row, parent_document_id=main_doc_id)
                _backfill_linked_documents(conn, row, parent_document_id=main_doc_id)

        after = _semantic_counts(conn)

    return BackfillSummary(
        documents=after["documents"] - before["documents"],
        relations=after["relations"] - before["relations"],
        metadata=after["metadata"] - before["metadata"],
    )


def get_semantic_summary(db_path: Path | str) -> SemanticSummary:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        totals = _semantic_counts(conn)
        return SemanticSummary(
            total_documents=totals["documents"],
            total_relations=totals["relations"],
            total_metadata=totals["metadata"],
            total_workflows=totals["workflows"],
            documents_by_type=_count_map(conn, "documents", "doc_type"),
            documents_by_platform=_count_map(conn, "documents", "platform"),
            relations_by_type=_count_map(conn, "document_relations", "relation_type"),
        )


def inspect_documents(
    db_path: Path | str,
    limit: int = 20,
    platform: str | None = None,
    doc_type: str | None = None,
) -> list[sqlite3.Row]:
    init_db(db_path)
    where = ["1 = 1"]
    params: list[Any] = []
    if platform:
        where.append("platform = ?")
        params.append(platform)
    if doc_type:
        where.append("doc_type = ?")
        params.append(doc_type)
    params.append(limit)

    with closing(connect(db_path)) as conn:
        return conn.execute(
            f"""
            SELECT *
            FROM documents
            WHERE {' AND '.join(where)}
            ORDER BY updated_at DESC, id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()


def inspect_document_relations(
    db_path: Path | str,
    limit: int = 20,
) -> list[sqlite3.Row]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        return conn.execute(
            """
            SELECT
                rel.id,
                rel.relation_type,
                rel.anchor_url,
                rel.created_at,
                source.id AS from_document_id,
                source.doc_type AS from_doc_type,
                source.url AS from_url,
                target.id AS to_document_id,
                target.doc_type AS to_doc_type,
                target.url AS to_url
            FROM document_relations AS rel
            JOIN documents AS source ON source.id = rel.from_document_id
            JOIN documents AS target ON target.id = rel.to_document_id
            ORDER BY rel.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def format_semantic_summary(summary: SemanticSummary) -> str:
    lines = [
        f"documents: {summary.total_documents}",
        f"document_relations: {summary.total_relations}",
        f"document_metadata: {summary.total_metadata}",
        f"workflow_entries: {summary.total_workflows}",
        "",
        "documents by type:",
    ]
    lines.extend(_format_count_map(summary.documents_by_type))
    lines.append("")
    lines.append("documents by platform:")
    lines.extend(_format_count_map(summary.documents_by_platform))
    lines.append("")
    lines.append("relations by type:")
    lines.extend(_format_count_map(summary.relations_by_type))
    return "\n".join(lines)


def format_documents(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return "No semantic documents found."
    blocks = []
    for row in rows:
        blocks.append(
            "\n".join(
                [
                    f"document_id: {row['id']}",
                    f"  source_link_id: {_display(row['source_link_id'])}",
                    f"  fetch_id: {_display(row['fetch_id'])}",
                    f"  parent_document_id: {_display(row['parent_document_id'])}",
                    f"  doc_type: {row['doc_type']}",
                    f"  platform: {row['platform']}",
                    f"  url: {_display(row['url'])}",
                    f"  title: {_display(row['title'])}",
                    f"  author: {_display(row['author'])}",
                    f"  published_at: {_display(row['published_at'])}",
                    f"  quality_status: {row['quality_status']}",
                    f"  raw_content_path: {_display(row['raw_content_path'])}",
                    f"  text_preview: {_preview(row['text_content'])}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_document_relations(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return "No semantic document relations found."
    blocks = []
    for row in rows:
        blocks.append(
            "\n".join(
                [
                    f"relation_id: {row['id']}",
                    f"  relation_type: {row['relation_type']}",
                    f"  from_document_id: {row['from_document_id']} ({row['from_doc_type']})",
                    f"  to_document_id: {row['to_document_id']} ({row['to_doc_type']})",
                    f"  anchor_url: {_display(row['anchor_url'])}",
                    f"  from_url: {_display(row['from_url'])}",
                    f"  to_url: {_display(row['to_url'])}",
                ]
            )
        )
    return "\n\n".join(blocks)


def _backfill_primary_document(conn: sqlite3.Connection, row: sqlite3.Row) -> int | None:
    platform = row["platform"]
    if platform == "github":
        text = row["clean_main_text"] or row["main_text"] or ""
        doc_type = "github_readme"
        author = row["repo_owner"]
        summary = row["repo_description"]
        raw_path = row["raw_html_path"]
    elif platform == "x":
        text = row["combined_context"] or row["combined_text"] or row["main_text"] or ""
        doc_type = "tweet"
        author = row["x_author"]
        summary = _summarize(row["main_text"])
        raw_path = row["raw_response_path"] or row["raw_html_path"]
    else:
        text = row["clean_main_text"] or row["main_text"] or ""
        doc_type = _doc_type_for_platform(platform)
        author = None
        summary = _summarize(text)
        raw_path = row["raw_response_path"] or row["raw_html_path"]

    if not text.strip():
        return None

    document_id = _upsert_document(
        conn,
        source_link_id=row["link_id"],
        fetch_id=row["fetch_id"],
        parent_document_id=None,
        doc_type=doc_type,
        platform=platform,
        url=row["final_url"] or row["original_url"],
        canonical_url=row["canonical_url"] or row["final_url"],
        title=row["title"],
        author=author,
        published_at=row["x_created_at"] if platform == "x" else None,
        text_content=text,
        summary_text=summary,
        raw_content_path=raw_path,
        quality_status="ok",
        quality_notes=None,
    )
    _upsert_metadata(conn, document_id, "source_fetch", _source_metadata(row))
    if platform == "github":
        _upsert_metadata(conn, document_id, "github", _github_metadata(row))
    elif platform == "x":
        _upsert_metadata(conn, document_id, "x", _x_metadata(row))
    return document_id


def _backfill_quoted_tweet(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    parent_document_id: int,
) -> None:
    if not row["quoted_post_id"] and not row["quoted_text"]:
        return
    quoted_url = (
        f"https://x.com/i/status/{row['quoted_post_id']}"
        if row["quoted_post_id"]
        else f"{row['final_url']}#quoted"
    )
    quoted_text = row["quoted_text"] or ""
    document_id = _upsert_document(
        conn,
        source_link_id=row["link_id"],
        fetch_id=row["fetch_id"],
        parent_document_id=parent_document_id,
        doc_type="quoted_tweet",
        platform="x",
        url=quoted_url,
        canonical_url=quoted_url,
        title=None,
        author=row["quoted_author"],
        published_at=row["quoted_created_at"],
        text_content=quoted_text,
        summary_text=_summarize(quoted_text),
        raw_content_path=row["raw_response_path"] or row["raw_html_path"],
        quality_status="ok" if quoted_text else "metadata_only",
        quality_notes=None if quoted_text else "Quoted tweet id was present but text was unavailable.",
    )
    _upsert_metadata(
        conn,
        document_id,
        "x",
        {
            "post_id": row["quoted_post_id"],
            "author": row["quoted_author"],
            "created_at": row["quoted_created_at"],
        },
    )
    _upsert_relation(conn, parent_document_id, document_id, "quotes", quoted_url)


def _backfill_linked_documents(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    parent_document_id: int,
) -> None:
    for item in _json_list(row["linked_contents_json"]):
        if not isinstance(item, dict):
            continue
        text = str(item.get("extracted_text") or "").strip()
        url = str(item.get("url") or "").strip()
        if not text or not url:
            continue
        platform = str(item.get("platform") or "web")
        document_id = _upsert_document(
            conn,
            source_link_id=row["link_id"],
            fetch_id=row["fetch_id"],
            parent_document_id=parent_document_id,
            doc_type=_linked_doc_type(platform),
            platform=platform,
            url=url,
            canonical_url=url,
            title=item.get("title"),
            author=None,
            published_at=None,
            text_content=text,
            summary_text=_summarize(text),
            raw_content_path=None,
            quality_status="ok",
            quality_notes=None,
        )
        _upsert_metadata(conn, document_id, "linked_content", item)
        _upsert_relation(conn, parent_document_id, document_id, "links_to", url)


def _upsert_document(
    conn: sqlite3.Connection,
    *,
    source_link_id: int,
    fetch_id: int,
    parent_document_id: int | None,
    doc_type: str,
    platform: str,
    url: str | None,
    canonical_url: str | None,
    title: str | None,
    author: str | None,
    published_at: str | None,
    text_content: str,
    summary_text: str | None,
    raw_content_path: str | None,
    quality_status: str,
    quality_notes: str | None,
) -> int:
    conn.execute(
        """
        INSERT INTO documents (
            source_link_id, fetch_id, parent_document_id, doc_type, platform,
            url, canonical_url, title, author, published_at, text_content,
            summary_text, raw_content_path, quality_status, quality_notes, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(source_link_id, fetch_id, doc_type, url) DO UPDATE SET
            parent_document_id = excluded.parent_document_id,
            platform = excluded.platform,
            canonical_url = excluded.canonical_url,
            title = excluded.title,
            author = excluded.author,
            published_at = excluded.published_at,
            text_content = excluded.text_content,
            summary_text = excluded.summary_text,
            raw_content_path = excluded.raw_content_path,
            quality_status = excluded.quality_status,
            quality_notes = excluded.quality_notes,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            source_link_id,
            fetch_id,
            parent_document_id,
            doc_type,
            platform,
            url,
            canonical_url,
            title,
            author,
            published_at,
            text_content,
            summary_text,
            raw_content_path,
            quality_status,
            quality_notes,
        ),
    )
    row = conn.execute(
        """
        SELECT id
        FROM documents
        WHERE source_link_id = ?
          AND fetch_id = ?
          AND doc_type = ?
          AND url = ?
        """,
        (source_link_id, fetch_id, doc_type, url),
    ).fetchone()
    return int(row["id"])


def _upsert_relation(
    conn: sqlite3.Connection,
    from_document_id: int,
    to_document_id: int,
    relation_type: str,
    anchor_url: str | None,
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO document_relations (
            from_document_id, to_document_id, relation_type, anchor_url
        )
        VALUES (?, ?, ?, ?)
        """,
        (from_document_id, to_document_id, relation_type, anchor_url),
    )


def _upsert_metadata(
    conn: sqlite3.Connection,
    document_id: int,
    metadata_type: str,
    data: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO document_metadata (document_id, metadata_type, json_data)
        VALUES (?, ?, ?)
        ON CONFLICT(document_id, metadata_type) DO UPDATE SET
            json_data = excluded.json_data
        """,
        (document_id, metadata_type, json.dumps(data, ensure_ascii=False, sort_keys=True)),
    )


def _semantic_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        "documents": _table_count(conn, "documents"),
        "relations": _table_count(conn, "document_relations"),
        "metadata": _table_count(conn, "document_metadata"),
        "workflows": _table_count(conn, "workflow_entries"),
    }


def _table_count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])


def _count_map(conn: sqlite3.Connection, table_name: str, column_name: str) -> dict[str, int]:
    rows = conn.execute(
        f"""
        SELECT {column_name} AS key, COUNT(*) AS count
        FROM {table_name}
        GROUP BY {column_name}
        ORDER BY {column_name}
        """
    ).fetchall()
    return {str(row["key"]): int(row["count"]) for row in rows}


def _source_metadata(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "source_link_id": row["link_id"],
        "fetch_id": row["fetch_id"],
        "fetch_status": row["fetch_status"],
        "extracted_links": _json_list(row["extracted_links_json"]),
    }


def _github_metadata(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "repo_owner": row["repo_owner"],
        "repo_name": row["repo_name"],
        "repo_description": row["repo_description"],
    }


def _x_metadata(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "post_id": row["x_post_id"],
        "author": row["x_author"],
        "created_at": row["x_created_at"],
        "media_urls": _json_list(row["x_media_urls_json"]),
        "quoted_post_id": row["quoted_post_id"],
        "extracted_links": _json_list(row["extracted_links_json"]),
    }


def _doc_type_for_platform(platform: str) -> str:
    return {
        "arxiv": "paper",
        "pdf": "pdf",
        "youtube": "video_page",
    }.get(platform, "web_page")


def _linked_doc_type(platform: str) -> str:
    return {
        "github": "linked_github_readme",
        "x": "linked_tweet",
        "arxiv": "linked_paper",
        "pdf": "linked_pdf",
    }.get(platform, "linked_web_page")


def _json_list(value: object) -> list[Any]:
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _summarize(value: object) -> str:
    return shorten(" ".join(str(value or "").split()), width=300, placeholder="...")


def _preview(value: object) -> str:
    return shorten(" ".join(str(value or "").split()), width=PREVIEW_WIDTH, placeholder="...")


def _format_count_map(values: dict[str, int]) -> list[str]:
    if not values:
        return ["  - none"]
    return [f"  - {key}: {count}" for key, count in values.items()]


def _display(value: object) -> str:
    if value is None or value == "":
        return "-"
    return str(value)
