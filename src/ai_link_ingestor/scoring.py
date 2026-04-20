"""Rule-based document scoring for ranked category results."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db import connect, init_db
from .document_quality import detect_noise

COUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(k|m)?", re.IGNORECASE)
WRAPPER_NOISE_NOTES = {
    "browser JavaScript disabled page",
    "generic X missing-page chrome",
}


@dataclass(frozen=True)
class ScoreDocumentsResult:
    documents_scored: int
    scores_added: int
    scores_total: int


def score_documents(
    db_path: Path | str,
    category: str | None = None,
    limit: int | None = None,
    min_confidence: float | None = None,
    primary_only: bool = False,
    clean_only: bool = True,
) -> ScoreDocumentsResult:
    """Score documents using current category assignments and document text."""
    init_db(db_path)
    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "document_scores")
        documents = _candidate_documents(
            conn,
            category=category,
            limit=limit,
            min_confidence=min_confidence,
            primary_only=primary_only,
            clean_only=clean_only,
        )
        for document in documents:
            scores = _score_document(document)
            _upsert_score(conn, int(document["document_id"]), scores)
        after = _count(conn, "document_scores")
    return ScoreDocumentsResult(
        documents_scored=len(documents),
        scores_added=after - before,
        scores_total=after,
    )


def score_document_ids(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...],
) -> ScoreDocumentsResult:
    """Score specific semantic documents by id."""
    init_db(db_path)
    unique_ids = sorted(set(document_ids))
    if not unique_ids:
        with closing(connect(db_path)) as conn:
            total = _count(conn, "document_scores")
        return ScoreDocumentsResult(
            documents_scored=0,
            scores_added=0,
            scores_total=total,
        )

    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "document_scores")
        documents = _documents_by_id(conn, unique_ids)
        for document in documents:
            scores = _score_document(document)
            _upsert_score(conn, int(document["document_id"]), scores)
        after = _count(conn, "document_scores")
    return ScoreDocumentsResult(
        documents_scored=len(documents),
        scores_added=after - before,
        scores_total=after,
    )


def inspect_scores(
    db_path: Path | str,
    category: str | None = None,
    limit: int = 20,
    min_confidence: float | None = None,
    min_score: float | None = None,
    primary_only: bool = False,
    clean_only: bool = True,
) -> list[sqlite3.Row]:
    """Inspect document scores ordered by overall score."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        return _scored_rows(
            conn,
            category=category,
            limit=limit,
            min_confidence=min_confidence,
            min_score=min_score,
            primary_only=primary_only,
            clean_only=clean_only,
        )


def top_items(
    db_path: Path | str,
    category: str,
    limit: int = 3,
    min_confidence: float | None = None,
    min_score: float = 0.5,
    primary_only: bool = True,
    clean_only: bool = True,
) -> list[sqlite3.Row]:
    """Return top scored items for a category."""
    return inspect_scores(
        db_path=db_path,
        category=category,
        limit=limit,
        min_confidence=min_confidence,
        min_score=min_score,
        primary_only=primary_only,
        clean_only=clean_only,
    )


def format_scores(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return "No document scores found."
    blocks = []
    for row in rows:
        blocks.append(
            "\n".join(
                [
                    f"document_id: {row['document_id']}",
                    f"  title: {_label(row)}",
                    f"  platform: {row['platform']}",
                    f"  category: {row['category'] or '-'}",
                    f"  overall_score: {row['overall_score']:.2f}",
                    f"  popularity_score: {row['popularity_score']:.2f}",
                    f"  feature_score: {row['feature_score']:.2f}",
                    f"  community_score: {row['community_score']:.2f}",
                    f"  freshness_score: {row['freshness_score']:.2f}",
                    f"  workflow_relevance_score: {row['workflow_relevance_score']:.2f}",
                    f"  reason: {row['score_notes'] or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_top_items(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return "No top items found."
    blocks = []
    for index, row in enumerate(rows, start=1):
        blocks.append(
            "\n".join(
                [
                    f"{index}. document_id: {row['document_id']}",
                    f"   label: {_label(row)}",
                    f"   platform: {row['platform']}",
                    f"   overall_score: {row['overall_score']:.2f}",
                    f"   short_reason: {row['score_notes'] or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def _candidate_documents(
    conn: sqlite3.Connection,
    category: str | None,
    limit: int | None,
    min_confidence: float | None,
    primary_only: bool,
    clean_only: bool,
) -> list[sqlite3.Row]:
    where, params = _category_filters(category, min_confidence, primary_only, clean_only)
    limit_clause = "LIMIT ?" if limit is not None else ""
    if limit is not None:
        params.append(limit)
    return conn.execute(
        f"""
        SELECT
            documents.id AS document_id,
            documents.doc_type,
            documents.platform,
            documents.title,
            documents.url,
            documents.published_at,
            documents.text_content,
            documents.quality_status,
            categories.name AS category,
            document_categories.confidence
        FROM documents
        LEFT JOIN document_categories
            ON document_categories.document_id = documents.id
           AND (
               (? IS NULL AND document_categories.is_primary = 1)
               OR (? IS NOT NULL)
           )
        LEFT JOIN categories ON categories.id = document_categories.category_id
        WHERE {' AND '.join(where)}
        GROUP BY documents.id
        ORDER BY documents.id
        {limit_clause}
        """,
        (category, category, *params),
    ).fetchall()


def _scored_rows(
    conn: sqlite3.Connection,
    category: str | None,
    limit: int,
    min_confidence: float | None,
    min_score: float | None,
    primary_only: bool,
    clean_only: bool,
) -> list[sqlite3.Row]:
    where, params = _category_filters(category, min_confidence, primary_only, clean_only)
    if min_score is not None:
        where.append("scores.overall_score >= ?")
        params.append(min_score)
    params.append(limit)
    return conn.execute(
        f"""
        SELECT
            documents.id AS document_id,
            documents.doc_type,
            documents.platform,
            documents.title,
            documents.url,
            documents.text_content,
            categories.name AS category,
            document_categories.confidence,
            scores.popularity_score,
            scores.feature_score,
            scores.community_score,
            scores.freshness_score,
            scores.workflow_relevance_score,
            scores.overall_score,
            scores.score_notes
        FROM document_scores AS scores
        JOIN documents ON documents.id = scores.document_id
        LEFT JOIN document_categories
            ON document_categories.document_id = documents.id
           AND (
               (? IS NULL AND document_categories.is_primary = 1)
               OR (? IS NOT NULL)
           )
        LEFT JOIN categories ON categories.id = document_categories.category_id
        WHERE {' AND '.join(where)}
        GROUP BY documents.id
        ORDER BY scores.overall_score DESC, documents.id DESC
        LIMIT ?
        """,
        (category, category, *params),
    ).fetchall()


def _documents_by_id(
    conn: sqlite3.Connection,
    document_ids: list[int],
) -> list[sqlite3.Row]:
    placeholders = ", ".join("?" for _id in document_ids)
    return conn.execute(
        f"""
        SELECT
            documents.id AS document_id,
            documents.doc_type,
            documents.platform,
            documents.title,
            documents.url,
            documents.published_at,
            documents.text_content,
            documents.quality_status,
            categories.name AS category,
            document_categories.confidence
        FROM documents
        LEFT JOIN document_categories
            ON document_categories.document_id = documents.id
           AND document_categories.is_primary = 1
        LEFT JOIN categories ON categories.id = document_categories.category_id
        WHERE documents.id IN ({placeholders})
        ORDER BY documents.id
        """,
        tuple(document_ids),
    ).fetchall()


def _category_filters(
    category: str | None,
    min_confidence: float | None,
    primary_only: bool,
    clean_only: bool,
) -> tuple[list[str], list[object]]:
    where = ["1 = 1"]
    params: list[object] = []
    if clean_only:
        where.append("documents.quality_status != 'weak'")
    if category:
        where.append("categories.name = ?")
        params.append(category)
    if primary_only:
        where.append("document_categories.is_primary = 1")
    if min_confidence is not None:
        where.append("document_categories.confidence >= ?")
        params.append(min_confidence)
    return where, params


def _score_document(row: sqlite3.Row) -> dict[str, float | str]:
    text = str(row["text_content"] or "")
    wrapper_notes = _wrapper_noise_notes(text)
    if wrapper_notes:
        notes = "excluded wrapper/no-JS artifact: " + "; ".join(wrapper_notes)
        return {
            "popularity_score": 0.0,
            "feature_score": 0.0,
            "community_score": 0.0,
            "freshness_score": 0.0,
            "workflow_relevance_score": 0.0,
            "overall_score": 0.0,
            "score_notes": notes,
        }
    lowered = text.casefold()
    popularity = _popularity_score(text)
    feature = _feature_score(lowered)
    community = _community_score(lowered)
    freshness = _freshness_score(row)
    workflow = _workflow_score(lowered)
    overall = (
        popularity * 0.20
        + feature * 0.20
        + community * 0.15
        + freshness * 0.15
        + workflow * 0.30
    )
    notes = _score_notes(popularity, feature, community, freshness, workflow)
    return {
        "popularity_score": popularity,
        "feature_score": feature,
        "community_score": community,
        "freshness_score": freshness,
        "workflow_relevance_score": workflow,
        "overall_score": overall,
        "score_notes": notes,
    }


def _popularity_score(text: str) -> float:
    lowered = text.casefold()
    score = 0.2
    if any(term in lowered for term in ("star", "stars", "fork", "forks", "upvotes", "views")):
        score += 0.2
    max_number = 0.0
    for match in COUNT_RE.finditer(text):
        value = float(match.group(1))
        suffix = (match.group(2) or "").lower()
        if suffix == "k":
            value *= 1_000
        elif suffix == "m":
            value *= 1_000_000
        max_number = max(max_number, value)
    if max_number >= 100_000:
        score += 0.5
    elif max_number >= 10_000:
        score += 0.4
    elif max_number >= 1_000:
        score += 0.3
    elif max_number >= 100:
        score += 0.15
    return _clamp(score)


def _feature_score(text: str) -> float:
    signals = (
        "features",
        "supports",
        "overview",
        "installation",
        "usage",
        "api",
        "workflow",
        "examples",
        "architecture",
    )
    return _clamp(0.25 + 0.09 * sum(signal in text for signal in signals))


def _community_score(text: str) -> float:
    signals = (
        "github",
        "discord",
        "community",
        "contributors",
        "open source",
        "stars",
        "forks",
        "hacker news",
        "reddit",
    )
    return _clamp(0.2 + 0.09 * sum(signal in text for signal in signals))


def _freshness_score(row: sqlite3.Row) -> float:
    if row["published_at"]:
        return 0.8
    text = str(row["text_content"] or "").casefold()
    if any(term in text for term in ("2026", "new", "introducing", "launch", "now")):
        return 0.7
    return 0.45


def _workflow_score(text: str) -> float:
    signals = (
        "workflow",
        "how to",
        "usage",
        "install",
        "setup",
        "run",
        "step",
        "agent",
        "automation",
        "cli",
        "integration",
    )
    return _clamp(0.25 + 0.08 * sum(signal in text for signal in signals))


def _score_notes(
    popularity: float,
    feature: float,
    community: float,
    freshness: float,
    workflow: float,
) -> str:
    parts = []
    if popularity >= 0.7:
        parts.append("strong popularity signals")
    if feature >= 0.7:
        parts.append("rich feature/usage detail")
    if community >= 0.7:
        parts.append("community/reputation signals")
    if freshness >= 0.7:
        parts.append("fresh or recent item")
    if workflow >= 0.7:
        parts.append("high workflow relevance")
    return "; ".join(parts) or "baseline rule-based score"


def _wrapper_noise_notes(text: str) -> list[str]:
    return [note for note in detect_noise(text) if note in WRAPPER_NOISE_NOTES]


def _upsert_score(conn: sqlite3.Connection, document_id: int, scores: dict[str, float | str]) -> None:
    conn.execute(
        """
        INSERT INTO document_scores (
            document_id, popularity_score, feature_score, community_score,
            freshness_score, workflow_relevance_score, overall_score,
            score_notes, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(document_id) DO UPDATE SET
            popularity_score = excluded.popularity_score,
            feature_score = excluded.feature_score,
            community_score = excluded.community_score,
            freshness_score = excluded.freshness_score,
            workflow_relevance_score = excluded.workflow_relevance_score,
            overall_score = excluded.overall_score,
            score_notes = excluded.score_notes,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            document_id,
            scores["popularity_score"],
            scores["feature_score"],
            scores["community_score"],
            scores["freshness_score"],
            scores["workflow_relevance_score"],
            scores["overall_score"],
            scores["score_notes"],
        ),
    )


def _label(row: sqlite3.Row) -> str:
    return row["title"] or row["url"] or str(row["text_content"] or "")[:80] or "-"


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])
