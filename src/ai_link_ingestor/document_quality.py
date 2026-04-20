"""Document quality inspection and noisy document marking."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db import connect, init_db

NOISY_PATTERNS: tuple[tuple[str, str], ...] = (
    ("JavaScript is not available", "browser JavaScript disabled page"),
    ("Please enable JavaScript", "browser JavaScript disabled page"),
    ("About Press Copyright Contact us", "YouTube site chrome"),
    ("Nothing to see here", "generic X missing-page chrome"),
    ("Looks like this page doesn’t exist", "generic X missing-page chrome"),
    ("This object does not exist or is not publicly accessible", "generic storage 404 page"),
)


@dataclass(frozen=True)
class MarkNoisyResult:
    reviewed: int
    marked_weak: int


@dataclass(frozen=True)
class MarkDuplicateResult:
    duplicate_groups: int
    documents_marked: int


def inspect_document_quality(
    db_path: Path | str,
    limit: int = 20,
    only_noisy: bool = False,
    clean_only: bool = False,
) -> list[sqlite3.Row]:
    """Inspect document quality alongside primary category assignments."""
    init_db(db_path)
    filters = ["1 = 1"]
    if only_noisy:
        filters.append("documents.quality_status = 'weak'")
    if clean_only:
        filters.append("documents.quality_status != 'weak'")

    with closing(connect(db_path)) as conn:
        return conn.execute(
            f"""
            SELECT
                documents.id AS document_id,
                documents.doc_type,
                documents.platform,
                documents.quality_status,
                documents.quality_notes,
                categories.name AS primary_category,
                document_categories.confidence,
                substr(replace(replace(documents.text_content, char(10), ' '), char(13), ' '), 1, 200) AS preview
            FROM documents
            LEFT JOIN document_categories
                ON document_categories.document_id = documents.id
               AND document_categories.is_primary = 1
            LEFT JOIN categories
                ON categories.id = document_categories.category_id
            WHERE {' AND '.join(filters)}
            ORDER BY
                CASE documents.quality_status WHEN 'weak' THEN 0 ELSE 1 END,
                documents.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def mark_noisy_documents(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
) -> MarkNoisyResult:
    """Mark documents containing common low-value page chrome as weak."""
    init_db(db_path)
    marked = 0
    with closing(connect(db_path)) as conn, conn:
        ids_clause = ""
        params: list[object] = []
        if document_ids is not None:
            if document_ids:
                placeholders = ", ".join("?" for _document_id in document_ids)
                ids_clause = f"WHERE id IN ({placeholders})"
                params.extend(document_ids)
            else:
                ids_clause = "WHERE 0 = 1"
        rows = conn.execute(
            f"""
            SELECT id, text_content, quality_status
            FROM documents
            {ids_clause}
            ORDER BY id
            """,
            tuple(params),
        ).fetchall()
        for row in rows:
            notes = detect_noise(row["text_content"] or "")
            if not notes:
                continue
            note_text = "; ".join(notes)
            before_changes = conn.total_changes
            conn.execute(
                """
                UPDATE documents
                SET quality_status = 'weak',
                    quality_notes = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                  AND (
                      quality_status != 'weak'
                      OR COALESCE(quality_notes, '') != ?
                  )
                """,
                (note_text, row["id"], note_text),
            )
            if conn.total_changes > before_changes:
                marked += 1
    return MarkNoisyResult(reviewed=len(rows), marked_weak=marked)


def inspect_duplicate_documents(
    db_path: Path | str,
    limit: int = 20,
) -> list[sqlite3.Row]:
    """Find likely duplicate documents by URL or similar text prefix."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        return conn.execute(
            """
            WITH candidates AS (
                SELECT
                    *,
                    COALESCE(canonical_url, url, '') AS normalized_url_key,
                    platform || ':' || substr(
                        lower(replace(replace(text_content, char(10), ' '), char(13), ' ')),
                        1,
                        180
                    ) AS text_prefix_key
                FROM documents
            ),
            duplicate_keys AS (
                SELECT 'same_url' AS duplicate_reason, normalized_url_key AS key
                FROM candidates
                WHERE normalized_url_key != ''
                GROUP BY normalized_url_key
                HAVING COUNT(*) > 1
                UNION ALL
                SELECT 'similar_text_prefix' AS duplicate_reason, text_prefix_key AS key
                FROM candidates
                WHERE length(text_prefix_key) > 40
                GROUP BY text_prefix_key
                HAVING COUNT(*) > 1
            )
            SELECT
                candidates.id AS document_id,
                candidates.doc_type,
                candidates.platform,
                candidates.url,
                candidates.quality_status,
                candidates.quality_notes,
                duplicate_keys.duplicate_reason,
                duplicate_keys.key AS duplicate_key,
                substr(replace(replace(candidates.text_content, char(10), ' '), char(13), ' '), 1, 200) AS preview
            FROM duplicate_keys
            JOIN candidates
              ON (
                  duplicate_keys.duplicate_reason = 'same_url'
                  AND duplicate_keys.key = candidates.normalized_url_key
              )
              OR (
                  duplicate_keys.duplicate_reason = 'similar_text_prefix'
                  AND duplicate_keys.key = candidates.text_prefix_key
              )
            ORDER BY duplicate_keys.duplicate_reason, duplicate_keys.key, candidates.id
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def mark_duplicate_documents(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
) -> MarkDuplicateResult:
    """Mark duplicate documents as weak without deleting rows."""
    init_db(db_path)
    marked = 0
    groups = 0
    if document_ids is not None and not document_ids:
        with closing(connect(db_path)) as conn:
            groups = len(_duplicate_groups(conn))
        return MarkDuplicateResult(duplicate_groups=groups, documents_marked=0)
    target_ids = set(document_ids or [])
    with closing(connect(db_path)) as conn, conn:
        duplicate_groups = _duplicate_groups(conn)
        groups = len(duplicate_groups)
        for reason, _key, group_document_ids in duplicate_groups:
            keep_id = min(group_document_ids)
            for document_id in group_document_ids:
                if document_id == keep_id:
                    continue
                if target_ids and document_id not in target_ids:
                    continue
                note = f"likely duplicate ({reason}) of document {keep_id}"
                before_changes = conn.total_changes
                conn.execute(
                    """
                    UPDATE documents
                    SET quality_status = 'weak',
                        quality_notes = CASE
                            WHEN quality_notes IS NULL OR quality_notes = ''
                            THEN ?
                            WHEN instr(quality_notes, ?) = 0
                            THEN quality_notes || '; ' || ?
                            ELSE quality_notes
                        END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                      AND (
                          quality_status != 'weak'
                          OR quality_notes IS NULL
                          OR instr(quality_notes, ?) = 0
                      )
                    """,
                    (note, note, note, document_id, note),
                )
                if conn.total_changes > before_changes:
                    marked += 1
    return MarkDuplicateResult(duplicate_groups=groups, documents_marked=marked)


def detect_noise(text: str) -> list[str]:
    """Return quality notes for noisy/site-chrome patterns."""
    notes: list[str] = []
    compact = " ".join((text or "").split())
    lowered = compact.casefold()
    for pattern, note in NOISY_PATTERNS:
        if pattern.casefold() in lowered and note not in notes:
            notes.append(note)

    word_count = len(compact.split())
    if word_count < 8:
        notes.append("very short content")
    return notes


def format_document_quality(rows: list[sqlite3.Row]) -> str:
    """Format quality inspection rows for terminal output."""
    if not rows:
        return "No documents found."
    blocks = []
    for row in rows:
        confidence = row["confidence"]
        confidence_text = "-" if confidence is None else f"{confidence:.2f}"
        blocks.append(
            "\n".join(
                [
                    f"document_id: {row['document_id']}",
                    f"  doc_type: {row['doc_type']}",
                    f"  platform: {row['platform']}",
                    f"  quality_status: {row['quality_status']}",
                    f"  quality_notes: {row['quality_notes'] or '-'}",
                    f"  primary_category: {row['primary_category'] or '-'}",
                    f"  confidence: {confidence_text}",
                    f"  preview: {row['preview'] or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_duplicate_documents(rows: list[sqlite3.Row]) -> str:
    """Format duplicate document inspection rows."""
    if not rows:
        return "No likely duplicate documents found."
    blocks = []
    for row in rows:
        blocks.append(
            "\n".join(
                [
                    f"document_id: {row['document_id']}",
                    f"  duplicate_reason: {row['duplicate_reason']}",
                    f"  doc_type: {row['doc_type']}",
                    f"  platform: {row['platform']}",
                    f"  url: {row['url'] or '-'}",
                    f"  quality_status: {row['quality_status']}",
                    f"  quality_notes: {row['quality_notes'] or '-'}",
                    f"  preview: {row['preview'] or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def _duplicate_groups(conn: sqlite3.Connection) -> list[tuple[str, str, list[int]]]:
    rows = conn.execute(
        """
        SELECT id, platform, COALESCE(canonical_url, url, '') AS url_key,
               platform || ':' || substr(
                   lower(replace(replace(text_content, char(10), ' '), char(13), ' ')),
                   1,
                   180
               ) AS text_key
        FROM documents
        """
    ).fetchall()
    groups: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        if row["url_key"]:
            groups.setdefault(("same_url", row["url_key"]), []).append(int(row["id"]))
        if len(row["text_key"] or "") > 40:
            groups.setdefault(("similar_text_prefix", row["text_key"]), []).append(int(row["id"]))
    return [
        (reason, key, ids)
        for (reason, key), ids in groups.items()
        if len(ids) > 1
    ]
