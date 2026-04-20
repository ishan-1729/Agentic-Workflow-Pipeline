"""Enrich semantic document relations from URLs in tweet documents."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .db import connect, init_db
from .fetcher import fetch_non_x_links
from .linked_content import ExpandUrl, expand_redirects, extract_urls
from .semantic import backfill_documents, inspect_document_relations
from .url_utils import normalize_and_classify

FetchInsertedLinks = Callable[[list[int]], None]


@dataclass(frozen=True)
class EnrichLinksSummary:
    new_links: int
    fetched_links: int
    new_documents: int
    new_relations: int


def enrich_links(
    db_path: Path | str,
    cache_dir: Path | str,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
    max_iterations: int = 5,
    expand_url: ExpandUrl | None = None,
    fetch_inserted_links: FetchInsertedLinks | None = None,
    source_document_ids: list[int] | tuple[int, ...] | None = None,
) -> EnrichLinksSummary:
    """Create semantic linked documents and relations from tweet document URLs."""
    total = EnrichLinksSummary(0, 0, 0, 0)
    for _iteration in range(max(1, max_iterations)):
        current = _enrich_links_once(
            db_path=db_path,
            cache_dir=cache_dir,
            timeout=timeout,
            retries=retries,
            retry_delay=retry_delay,
            expand_url=expand_url,
            fetch_inserted_links=fetch_inserted_links,
            source_document_ids=source_document_ids,
        )
        total = EnrichLinksSummary(
            new_links=total.new_links + current.new_links,
            fetched_links=total.fetched_links + current.fetched_links,
            new_documents=total.new_documents + current.new_documents,
            new_relations=total.new_relations + current.new_relations,
        )
        if (
            current.new_links == 0
            and current.fetched_links == 0
            and current.new_documents == 0
            and current.new_relations == 0
        ):
            break
    return total


def _enrich_links_once(
    db_path: Path | str,
    cache_dir: Path | str,
    timeout: int,
    retries: int,
    retry_delay: int,
    expand_url: ExpandUrl | None,
    fetch_inserted_links: FetchInsertedLinks | None,
    source_document_ids: list[int] | tuple[int, ...] | None,
) -> EnrichLinksSummary:
    """Run one semantic link enrichment pass."""
    database = Path(db_path)
    cache = Path(cache_dir)
    init_db(database)
    expander = expand_url or expand_redirects

    with closing(connect(database)) as conn, conn:
        before_docs = _count(conn, "documents")
        before_relations = _count(conn, "document_relations")
        ids_clause = ""
        params: list[object] = []
        if source_document_ids is not None:
            if source_document_ids:
                placeholders = ", ".join("?" for _document_id in source_document_ids)
                ids_clause = f"AND id IN ({placeholders})"
                params.extend(source_document_ids)
            else:
                ids_clause = "AND 0 = 1"

        tweet_docs = conn.execute(
            f"""
            SELECT id, text_content, url
            FROM documents
            WHERE doc_type = 'tweet'
              {ids_clause}
            ORDER BY id
            """,
            tuple(params),
        ).fetchall()

        inserted_link_ids: list[int] = []
        fetch_link_ids: list[int] = []
        relation_jobs: list[tuple[int, int, str]] = []

        for tweet_doc in tweet_docs:
            source_url = _normalize_or_original(tweet_doc["url"])
            seen_for_doc = set()
            for raw_url in extract_urls(tweet_doc["text_content"] or ""):
                existing_link = _existing_link_for_raw_or_normalized_url(conn, raw_url)
                if existing_link:
                    link_id, normalized = existing_link
                    inserted = False
                else:
                    try:
                        expanded = expander(raw_url, timeout)
                        classified = normalize_and_classify(expanded)
                    except Exception:
                        continue
                    normalized = classified.normalized_url
                    link_id, inserted = _ensure_link(conn, raw_url, classified)

                if normalized == source_url or normalized in seen_for_doc:
                    continue
                seen_for_doc.add(normalized)
                if _relation_exists(conn, int(tweet_doc["id"]), normalized):
                    continue
                if inserted:
                    inserted_link_ids.append(link_id)
                    fetch_link_ids.append(link_id)
                elif not _has_fetch_attempt(conn, link_id):
                    fetch_link_ids.append(link_id)
                relation_jobs.append((int(tweet_doc["id"]), link_id, normalized))

    fetch_link_ids = list(dict.fromkeys(fetch_link_ids))
    if fetch_link_ids:
        if fetch_inserted_links is not None:
            fetch_inserted_links(fetch_link_ids)
        else:
            fetch_non_x_links(
                db_path=database,
                cache_dir=cache,
                retry_failed=True,
                timeout=timeout,
                retries=retries,
                retry_delay=retry_delay,
                link_ids=fetch_link_ids,
            )

    if fetch_link_ids:
        backfill = backfill_documents(database, link_ids=fetch_link_ids)
    elif source_document_ids is not None:
        backfill = backfill_documents(database, link_ids=[])
    else:
        backfill = backfill_documents(database)

    with closing(connect(database)) as conn, conn:
        for from_document_id, link_id, anchor_url in relation_jobs:
            target_document_id = _target_document_for_link(conn, link_id)
            if target_document_id is None:
                continue
            _insert_relation_if_missing(
                conn,
                from_document_id=from_document_id,
                to_document_id=target_document_id,
                anchor_url=anchor_url,
            )
        after_docs = _count(conn, "documents")
        after_relations = _count(conn, "document_relations")

    return EnrichLinksSummary(
        new_links=len(inserted_link_ids),
        fetched_links=len(fetch_link_ids),
        new_documents=max(backfill.documents, after_docs - before_docs),
        new_relations=after_relations - before_relations,
    )


def sample_enriched_relations(db_path: Path | str, limit: int = 5) -> list[sqlite3.Row]:
    return inspect_document_relations(db_path=db_path, limit=limit)


def _ensure_link(
    conn: sqlite3.Connection,
    raw_url: str,
    classified: object,
) -> tuple[int, bool]:
    existing = conn.execute(
        "SELECT id FROM links WHERE normalized_url = ?",
        (classified.normalized_url,),
    ).fetchone()
    if existing:
        return int(existing["id"]), False

    conn.execute(
        """
        INSERT INTO links (raw_url, normalized_url, platform, domain, source_path)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            raw_url,
            classified.normalized_url,
            classified.platform,
            classified.domain,
            "semantic-enrich-links",
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]), True


def _existing_link_for_raw_or_normalized_url(
    conn: sqlite3.Connection,
    raw_url: str,
) -> tuple[int, str] | None:
    row = conn.execute(
        """
        SELECT id, normalized_url
        FROM links
        WHERE raw_url = ?
           OR normalized_url = ?
        ORDER BY id
        LIMIT 1
        """,
        (raw_url, raw_url),
    ).fetchone()
    if row:
        return int(row["id"]), str(row["normalized_url"])

    try:
        normalized = normalize_and_classify(raw_url).normalized_url
    except Exception:
        return None
    row = conn.execute(
        """
        SELECT id, normalized_url
        FROM links
        WHERE normalized_url = ?
        ORDER BY id
        LIMIT 1
        """,
        (normalized,),
    ).fetchone()
    if row:
        return int(row["id"]), str(row["normalized_url"])
    return None


def _target_document_for_link(conn: sqlite3.Connection, link_id: int) -> int | None:
    row = conn.execute(
        """
        SELECT id
        FROM documents
        WHERE source_link_id = ?
        ORDER BY
            CASE doc_type
                WHEN 'tweet' THEN 0
                WHEN 'github_readme' THEN 1
                WHEN 'web_page' THEN 2
                ELSE 3
            END,
            id
        LIMIT 1
        """,
        (link_id,),
    ).fetchone()
    return int(row["id"]) if row else None


def _has_fetch_attempt(conn: sqlite3.Connection, link_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM link_fetches WHERE link_id = ?",
        (link_id,),
    ).fetchone()
    return row is not None


def _relation_exists(
    conn: sqlite3.Connection,
    from_document_id: int,
    anchor_url: str,
) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM document_relations
        WHERE from_document_id = ?
          AND relation_type = 'links_to'
          AND anchor_url = ?
        """,
        (from_document_id, anchor_url),
    ).fetchone()
    return row is not None


def _insert_relation_if_missing(
    conn: sqlite3.Connection,
    from_document_id: int,
    to_document_id: int,
    anchor_url: str,
) -> None:
    existing = conn.execute(
        """
        SELECT id
        FROM document_relations
        WHERE from_document_id = ?
          AND relation_type = 'links_to'
          AND anchor_url = ?
        """,
        (from_document_id, anchor_url),
    ).fetchone()
    if existing:
        return
    conn.execute(
        """
        INSERT INTO document_relations (
            from_document_id, to_document_id, relation_type, anchor_url
        )
        VALUES (?, ?, 'links_to', ?)
        """,
        (from_document_id, to_document_id, anchor_url),
    )


def _normalize_or_original(url: str | None) -> str:
    if not url:
        return ""
    try:
        return normalize_and_classify(url).normalized_url
    except Exception:
        return url


def _count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])
