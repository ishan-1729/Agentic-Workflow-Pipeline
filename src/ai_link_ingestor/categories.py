"""Rule-based semantic document category classification."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db import connect, init_db


INITIAL_CATEGORIES: dict[str, str] = {
    "memory_context": "Memory, context engineering, long-term state, retrieval, and context databases.",
    "agent_orchestration": "Multi-agent coordination, agent teams, routing, orchestration, and delegation.",
    "skills_extensions": "Agent skills, plugins, extensions, marketplaces, and reusable command packs.",
    "tooling_cli": "Developer CLIs, terminals, command-line workflows, and local tooling.",
    "automation_execution": "Autonomous execution, task runners, background agents, and operational automation.",
    "code_understanding": "Code analysis, repository understanding, diffs, refactoring, and program comprehension.",
    "reasoning_planning": "Planning, reasoning, deliberation, task decomposition, and decision workflows.",
    "knowledge_management": "Knowledge graphs, notes, documentation systems, search, and knowledge bases.",
    "evaluation_benchmarking": "Evaluation, benchmarks, verifiers, tests, metrics, and quality measurement.",
    "content_generation": "Generation of diagrams, writing, media, documents, or other content artifacts.",
    "learning_education": "Learning systems, tutoring, guides, courses, and educational workflows.",
    "research_papers": "Research papers, arXiv content, academic methods, and scientific results.",
    "platform_updates": "Product launches, model updates, platform announcements, and release news.",
}


CATEGORY_SIGNALS: dict[str, tuple[str, ...]] = {
    "memory_context": (
        "memory",
        "context",
        "context database",
        "retrieval",
        "rag",
        "knowledge graph",
        "obsidian",
        "notes",
    ),
    "agent_orchestration": (
        "multi-agent",
        "multi agent",
        "agent orchestration",
        "agent teams",
        "agents",
        "orchestration",
        "swarm",
        "delegation",
        "profiles",
    ),
    "skills_extensions": (
        "skill",
        "skills",
        "plugin",
        "extension",
        "marketplace",
        "command",
        "slash command",
    ),
    "tooling_cli": (
        "cli",
        "terminal",
        "command line",
        "npm i",
        "uv run",
        "install",
        "developer tool",
    ),
    "automation_execution": (
        "automation",
        "autonomous",
        "execute",
        "execution",
        "task runner",
        "background",
        "workflow",
        "pipeline",
    ),
    "code_understanding": (
        "code",
        "repository",
        "repo",
        "diff",
        "refactor",
        "source code",
        "pull request",
        "static analysis",
    ),
    "reasoning_planning": (
        "reasoning",
        "planning",
        "plan",
        "deliberation",
        "decompose",
        "strategy",
        "verifier",
    ),
    "knowledge_management": (
        "knowledge",
        "documentation",
        "docs",
        "search",
        "notebook",
        "wiki",
        "graph",
        "knowledge base",
    ),
    "evaluation_benchmarking": (
        "benchmark",
        "evaluation",
        "eval",
        "metric",
        "test",
        "quality",
        "score",
        "verifier",
    ),
    "content_generation": (
        "generate",
        "generation",
        "diagram",
        "svg",
        "png",
        "writing",
        "content",
        "media",
    ),
    "learning_education": (
        "learn",
        "learning",
        "tutor",
        "tutorial",
        "guide",
        "course",
        "education",
        "teach",
    ),
    "research_papers": (
        "arxiv",
        "paper",
        "research",
        "authors",
        "abstract",
        "submitted on",
    ),
    "platform_updates": (
        "launch",
        "introducing",
        "release",
        "update",
        "now available",
        "preview",
        "announcement",
        "new model",
    ),
}


@dataclass(frozen=True)
class SeedCategoriesResult:
    inserted: int
    total: int


@dataclass(frozen=True)
class ClassificationResult:
    documents_classified: int
    assignments_added: int
    assignments_total: int


def seed_categories(db_path: Path | str) -> SeedCategoriesResult:
    """Seed initial semantic categories idempotently."""
    init_db(db_path)
    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "categories")
        for name, description in INITIAL_CATEGORIES.items():
            conn.execute(
                """
                INSERT INTO categories (name, description)
                VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description = excluded.description
                """,
                (name, description),
            )
        after = _count(conn, "categories")
    return SeedCategoriesResult(inserted=after - before, total=after)


def classify_documents(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
    unclassified_only: bool = False,
) -> ClassificationResult:
    """Classify semantic documents into one primary and optional secondary categories."""
    seed_categories(db_path)
    init_db(db_path)
    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "document_categories")
        category_ids = _category_ids(conn)
        where = ["1 = 1"]
        params: list[object] = []
        if document_ids is not None:
            if document_ids:
                placeholders = ", ".join("?" for _document_id in document_ids)
                where.append(f"documents.id IN ({placeholders})")
                params.extend(document_ids)
            else:
                where.append("0 = 1")
        if unclassified_only:
            where.append(
                """
                NOT EXISTS (
                    SELECT 1
                    FROM document_categories
                    WHERE document_categories.document_id = documents.id
                )
                """
            )
        documents = conn.execute(
            f"""
            SELECT id, doc_type, platform, title, text_content, summary_text
            FROM documents
            WHERE {' AND '.join(where)}
            ORDER BY id
            """,
            tuple(params),
        ).fetchall()
        for document in documents:
            assignments = _classify_document(document)
            _upsert_assignments(conn, document["id"], assignments, category_ids)
        after = _count(conn, "document_categories")
    return ClassificationResult(
        documents_classified=len(documents),
        assignments_added=after - before,
        assignments_total=after,
    )


def category_summary(
    db_path: Path | str,
    exclude_weak: bool = True,
    primary_only: bool = False,
    min_confidence: float | None = None,
) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    """Return category counts and sample classified documents."""
    init_db(db_path)
    sample_filters = ["1 = 1"]
    params: list[object] = []
    if exclude_weak:
        sample_filters.append("documents.quality_status != 'weak'")
    if primary_only:
        sample_filters.append("document_categories.is_primary = 1")
    if min_confidence is not None:
        sample_filters.append("document_categories.confidence >= ?")
        params.append(min_confidence)
    params.append(10)

    with closing(connect(db_path)) as conn:
        counts = conn.execute(
            """
            SELECT
                categories.name,
                COUNT(document_categories.id) AS document_count,
                SUM(document_categories.is_primary = 1) AS primary_count
            FROM categories
            LEFT JOIN document_categories
                ON document_categories.category_id = categories.id
            GROUP BY categories.id
            ORDER BY document_count DESC, categories.name
            """
        ).fetchall()
        samples = conn.execute(
            f"""
            SELECT
                documents.id AS document_id,
                documents.doc_type,
                documents.platform,
                documents.url,
                categories.name AS category,
                document_categories.confidence,
                document_categories.is_primary,
                substr(replace(replace(documents.text_content, char(10), ' '), char(13), ' '), 1, 220) AS preview
            FROM document_categories
            JOIN categories ON categories.id = document_categories.category_id
            JOIN documents ON documents.id = document_categories.document_id
            WHERE {' AND '.join(sample_filters)}
            ORDER BY documents.id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
    return counts, samples


def format_category_summary(counts: list[sqlite3.Row], samples: list[sqlite3.Row]) -> str:
    lines = ["category summary:"]
    if not counts:
        lines.append("  - no categories found")
    for row in counts:
        lines.append(
            f"  - {row['name']}: {row['document_count']} documents ({row['primary_count'] or 0} primary)"
        )
    lines.append("")
    lines.append("sample classified documents:")
    if not samples:
        lines.append("  - none")
    for row in samples:
        primary = "primary" if row["is_primary"] else "secondary"
        lines.extend(
            [
                f"document_id: {row['document_id']}",
                f"  category: {row['category']} ({primary}, confidence={row['confidence']:.2f})",
                f"  doc_type: {row['doc_type']}",
                f"  platform: {row['platform']}",
                f"  url: {row['url'] or '-'}",
                f"  preview: {row['preview'] or '-'}",
            ]
        )
    return "\n".join(lines)


def inspect_categories(
    db_path: Path | str,
    category: str | None = None,
    platform: str | None = None,
    doc_type: str | None = None,
    limit: int = 20,
    clean_only: bool = False,
    primary_only: bool = False,
    min_confidence: float | None = None,
    exclude_weak: bool = False,
) -> list[sqlite3.Row]:
    """Inspect category assignments by document."""
    init_db(db_path)
    where = ["1 = 1"]
    params: list[object] = []
    if category:
        where.append(
            """
            EXISTS (
                SELECT 1
                FROM document_categories AS filter_dc
                JOIN categories AS filter_cat ON filter_cat.id = filter_dc.category_id
                WHERE filter_dc.document_id = documents.id
                  AND filter_cat.name = ?
            )
            """
        )
        params.append(category)
    if platform:
        where.append("documents.platform = ?")
        params.append(platform)
    if doc_type:
        where.append("documents.doc_type = ?")
        params.append(doc_type)
    if clean_only:
        where.append("documents.quality_status != 'weak'")
    if exclude_weak:
        where.append("documents.quality_status != 'weak'")
    if primary_only and category:
        where.append("primary_cat.name = ?")
        params.append(category)
    elif primary_only:
        where.append("primary_cat.name IS NOT NULL")
    if min_confidence is not None:
        where.append("primary_dc.confidence >= ?")
        params.append(min_confidence)
    params.append(limit)

    with closing(connect(db_path)) as conn:
        return conn.execute(
            f"""
            SELECT
                documents.id AS document_id,
                documents.doc_type,
                documents.platform,
                primary_cat.name AS primary_category,
                primary_dc.confidence AS primary_confidence,
                COALESCE(
                    GROUP_CONCAT(
                        CASE
                            WHEN secondary_cat.name IS NOT NULL
                            THEN secondary_cat.name || ':' || printf('%.2f', secondary_dc.confidence)
                        END,
                        ', '
                    ),
                    ''
                ) AS secondary_categories,
                substr(replace(replace(documents.text_content, char(10), ' '), char(13), ' '), 1, 200) AS preview
            FROM documents
            LEFT JOIN document_categories AS primary_dc
                ON primary_dc.document_id = documents.id
               AND primary_dc.is_primary = 1
            LEFT JOIN categories AS primary_cat
                ON primary_cat.id = primary_dc.category_id
            LEFT JOIN document_categories AS secondary_dc
                ON secondary_dc.document_id = documents.id
               AND secondary_dc.is_primary = 0
            LEFT JOIN categories AS secondary_cat
                ON secondary_cat.id = secondary_dc.category_id
            WHERE {' AND '.join(where)}
            GROUP BY documents.id
            ORDER BY documents.id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()


def inspect_uncertain_categories(
    db_path: Path | str,
    limit: int = 20,
) -> list[sqlite3.Row]:
    """Inspect low-confidence or weakly matched primary category assignments."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        return conn.execute(
            """
            SELECT
                documents.id AS document_id,
                documents.doc_type,
                documents.platform,
                primary_cat.name AS primary_category,
                primary_dc.confidence AS primary_confidence,
                COALESCE(
                    GROUP_CONCAT(
                        CASE
                            WHEN secondary_cat.name IS NOT NULL
                            THEN secondary_cat.name || ':' || printf('%.2f', secondary_dc.confidence)
                        END,
                        ', '
                    ),
                    ''
                ) AS secondary_categories,
                substr(replace(replace(documents.text_content, char(10), ' '), char(13), ' '), 1, 200) AS preview
            FROM documents
            LEFT JOIN document_categories AS primary_dc
                ON primary_dc.document_id = documents.id
               AND primary_dc.is_primary = 1
            LEFT JOIN categories AS primary_cat
                ON primary_cat.id = primary_dc.category_id
            LEFT JOIN document_categories AS secondary_dc
                ON secondary_dc.document_id = documents.id
               AND secondary_dc.is_primary = 0
            LEFT JOIN categories AS secondary_cat
                ON secondary_cat.id = secondary_dc.category_id
            GROUP BY documents.id
            HAVING primary_dc.confidence IS NULL
                OR primary_dc.confidence <= 0.50
                OR COUNT(secondary_dc.id) = 0
            ORDER BY
                COALESCE(primary_dc.confidence, 0.0) ASC,
                COUNT(secondary_dc.id) ASC,
                documents.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def format_category_inspection(rows: list[sqlite3.Row]) -> str:
    """Format category inspection rows for terminal output."""
    if not rows:
        return "No category assignments found."
    blocks = []
    for row in rows:
        confidence = row["primary_confidence"]
        confidence_text = "-" if confidence is None else f"{confidence:.2f}"
        blocks.append(
            "\n".join(
                [
                    f"document_id: {row['document_id']}",
                    f"  doc_type: {row['doc_type']}",
                    f"  platform: {row['platform']}",
                    f"  primary_category: {row['primary_category'] or '-'}",
                    f"  confidence: {confidence_text}",
                    f"  secondary_categories: {row['secondary_categories'] or '-'}",
                    f"  preview: {row['preview'] or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def _classify_document(document: sqlite3.Row) -> list[tuple[str, float, bool]]:
    text = " ".join(
        str(value or "")
        for value in (
            document["doc_type"],
            document["platform"],
            document["title"],
            document["summary_text"],
            document["text_content"],
        )
    ).casefold()

    scores = {
        category: _score_category(text, category, document)
        for category in INITIAL_CATEGORIES
    }
    if document["doc_type"] == "paper" or document["platform"] == "arxiv":
        scores["research_papers"] += 5.0
    if document["doc_type"] in {"github_readme", "linked_github_readme"}:
        scores["code_understanding"] += 2.0
    if document["doc_type"] in {"tweet", "quoted_tweet", "linked_tweet"}:
        scores["platform_updates"] += 0.5

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    primary_name, primary_score = ranked[0]
    if primary_score <= 0:
        primary_name = "knowledge_management"
        primary_score = 1.0

    assignments = [(primary_name, _confidence(primary_score), True)]
    for name, score in ranked:
        if name == primary_name:
            continue
        if score >= 2.0 and score >= primary_score * 0.45:
            assignments.append((name, _confidence(score), False))
    return assignments[:4]


def _score_category(text: str, category: str, document: sqlite3.Row) -> float:
    score = 0.0
    for signal in CATEGORY_SIGNALS[category]:
        if signal in text:
            score += 1.0
            if " " in signal:
                score += 0.5
    if category == "research_papers" and document["platform"] == "arxiv":
        score += 3.0
    return score


def _confidence(score: float) -> float:
    return max(0.35, min(0.95, 0.35 + score * 0.1))


def _upsert_assignments(
    conn: sqlite3.Connection,
    document_id: int,
    assignments: list[tuple[str, float, bool]],
    category_ids: dict[str, int],
) -> None:
    conn.execute(
        "UPDATE document_categories SET is_primary = 0 WHERE document_id = ?",
        (document_id,),
    )
    for name, confidence, is_primary in assignments:
        conn.execute(
            """
            INSERT INTO document_categories (
                document_id, category_id, confidence, is_primary
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(document_id, category_id) DO UPDATE SET
                confidence = excluded.confidence,
                is_primary = excluded.is_primary
            """,
            (document_id, category_ids[name], confidence, 1 if is_primary else 0),
        )


def _category_ids(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT id, name FROM categories").fetchall()
    return {row["name"]: int(row["id"]) for row in rows}


def _count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])
