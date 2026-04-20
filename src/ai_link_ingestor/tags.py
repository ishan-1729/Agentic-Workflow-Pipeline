"""Rule-based semantic document tagging."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db import connect, init_db


INITIAL_TAGS: dict[str, str] = {
    "memory": "Memory and persistent state for AI agents.",
    "hooks": "Hooks, callbacks, event triggers, and integrations.",
    "harness": "Harnesses, test harnesses, evaluation environments, and scaffolds.",
    "skills": "Reusable skills, plugins, extensions, and command packs.",
    "tools": "Developer tools, utilities, and supporting software.",
    "agents": "AI agents, multi-agent systems, and agent workflows.",
    "codex": "OpenAI Codex, Codex CLI, and related workflows.",
    "claude_code": "Claude Code and related Claude coding workflows.",
    "workflow": "Workflow, pipeline, process, or operational pattern.",
    "repo": "Repositories, source code, GitHub projects, and READMEs.",
    "benchmark": "Benchmarks, evaluation, scores, metrics, and tests.",
    "search": "Search, retrieval, discovery, and indexing.",
    "context": "Context engineering, context windows, RAG, and context databases.",
    "automation": "Automation, autonomous execution, task execution, and background jobs.",
}


TAG_SIGNALS: dict[str, tuple[str, ...]] = {
    "memory": (
        "persistent memory",
        "agent memory",
        "memory system",
        "long-term memory",
        "context memory",
        "remembers",
        "remember everything",
        "obsidian vault",
    ),
    "hooks": (
        "hooks",
        "lifecycle hook",
        "pre-tool",
        "post-tool",
        "pre execution",
        "post execution",
        "callback",
        "webhook",
        "event hook",
    ),
    "harness": (
        "test harness",
        "evaluation harness",
        "agent environment",
        "benchmark harness",
        "framework",
        "gym-anything",
        "environment",
    ),
    "skills": ("skill", "skills", "plugin", "extension", "marketplace", "command"),
    "tools": ("tool", "tools", "utility", "developer tool", "cli", "terminal"),
    "agents": ("agent", "agents", "multi-agent", "multi agent", "orchestration"),
    "codex": ("codex", "openai codex"),
    "claude_code": ("claude code", "claude-code", "claude"),
    "workflow": ("workflow", "pipeline", "process", "steps", "how to"),
    "repo": ("repo", "repository", "github", "readme", "pull request", "diff"),
    "benchmark": ("benchmark", "evaluation", "eval", "metric", "score", "test"),
    "search": ("search", "retrieval", "index", "discovery", "query"),
    "context": ("context", "context window", "rag", "context database"),
    "automation": ("automation", "automate", "autonomous", "execute", "runner"),
}


CATEGORY_TAGS: dict[str, tuple[str, ...]] = {
    "memory_context": ("context",),
    "agent_orchestration": ("agents", "workflow"),
    "skills_extensions": ("skills", "tools"),
    "tooling_cli": ("tools",),
    "automation_execution": ("automation", "workflow"),
    "code_understanding": ("repo", "tools"),
    "reasoning_planning": ("workflow",),
    "knowledge_management": ("search", "context"),
    "evaluation_benchmarking": ("benchmark",),
    "content_generation": ("workflow",),
    "learning_education": ("workflow",),
    "research_papers": ("benchmark",),
    "platform_updates": ("tools",),
}


@dataclass(frozen=True)
class SeedTagsResult:
    inserted: int
    total: int


@dataclass(frozen=True)
class TagDocumentsResult:
    documents_tagged: int
    assignments_added: int
    assignments_total: int


def seed_tags(db_path: Path | str) -> SeedTagsResult:
    """Seed initial tags idempotently."""
    init_db(db_path)
    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "tags")
        for name, description in INITIAL_TAGS.items():
            conn.execute(
                """
                INSERT INTO tags (name, description)
                VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description = excluded.description
                """,
                (name, description),
            )
        after = _count(conn, "tags")
    return SeedTagsResult(inserted=after - before, total=after)


def tag_documents(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
    untagged_only: bool = False,
) -> TagDocumentsResult:
    """Assign rule-based tags to semantic documents."""
    seed_tags(db_path)
    init_db(db_path)
    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "document_tags")
        tag_ids = _tag_ids(conn)
        where = ["1 = 1"]
        params: list[object] = []
        if document_ids is not None:
            if document_ids:
                placeholders = ", ".join("?" for _document_id in document_ids)
                where.append(f"documents.id IN ({placeholders})")
                params.extend(document_ids)
            else:
                where.append("0 = 1")
        if untagged_only:
            where.append(
                """
                NOT EXISTS (
                    SELECT 1
                    FROM document_tags
                    WHERE document_tags.document_id = documents.id
                )
                """
            )
        rows = conn.execute(
            f"""
            SELECT
                documents.id,
                documents.doc_type,
                documents.platform,
                documents.title,
                documents.text_content,
                documents.summary_text,
                GROUP_CONCAT(DISTINCT categories.name) AS categories,
                GROUP_CONCAT(DISTINCT document_metadata.json_data) AS metadata_json
            FROM documents
            LEFT JOIN document_categories ON document_categories.document_id = documents.id
            LEFT JOIN categories ON categories.id = document_categories.category_id
            LEFT JOIN document_metadata ON document_metadata.document_id = documents.id
            WHERE {' AND '.join(where)}
            GROUP BY documents.id
            ORDER BY documents.id
            """,
            tuple(params),
        ).fetchall()
        for row in rows:
            assignments = _tag_document(row)
            _delete_stale_assignments(conn, row["id"], assignments, tag_ids)
            for tag_name, confidence in assignments:
                conn.execute(
                    """
                    INSERT INTO document_tags (document_id, tag_id, confidence)
                    VALUES (?, ?, ?)
                    ON CONFLICT(document_id, tag_id) DO UPDATE SET
                        confidence = excluded.confidence
                    """,
                    (row["id"], tag_ids[tag_name], confidence),
                )
        after = _count(conn, "document_tags")
    return TagDocumentsResult(
        documents_tagged=len(rows),
        assignments_added=after - before,
        assignments_total=after,
    )


def tag_summary(
    db_path: Path | str,
    exclude_weak: bool = True,
    min_confidence: float | None = None,
) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    """Return tag counts and sample tagged documents."""
    init_db(db_path)
    filters = ["1 = 1"]
    params: list[object] = []
    if exclude_weak:
        filters.append("documents.quality_status != 'weak'")
    if min_confidence is not None:
        filters.append("document_tags.confidence >= ?")
        params.append(min_confidence)
    params.append(10)
    with closing(connect(db_path)) as conn:
        counts = conn.execute(
            """
            SELECT tags.name, COUNT(document_tags.id) AS document_count
            FROM tags
            LEFT JOIN document_tags ON document_tags.tag_id = tags.id
            GROUP BY tags.id
            ORDER BY document_count DESC, tags.name
            """
        ).fetchall()
        samples = conn.execute(
            f"""
            SELECT
                documents.id AS document_id,
                documents.doc_type,
                documents.platform,
                tags.name AS tag,
                document_tags.confidence,
                substr(replace(replace(documents.text_content, char(10), ' '), char(13), ' '), 1, 200) AS preview
            FROM document_tags
            JOIN tags ON tags.id = document_tags.tag_id
            JOIN documents ON documents.id = document_tags.document_id
            WHERE {' AND '.join(filters)}
            ORDER BY documents.id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
    return counts, samples


def inspect_tags(
    db_path: Path | str,
    tag: str | None = None,
    limit: int = 20,
    exclude_weak: bool = False,
    min_confidence: float | None = None,
    primary_category: str | None = None,
) -> list[sqlite3.Row]:
    """Inspect documents assigned to tags."""
    init_db(db_path)
    where = ["1 = 1"]
    params: list[object] = []
    if tag:
        where.append("tags.name = ?")
        params.append(tag)
    if exclude_weak:
        where.append("documents.quality_status != 'weak'")
    if min_confidence is not None:
        where.append("document_tags.confidence >= ?")
        params.append(min_confidence)
    if primary_category:
        where.append(
            """
            EXISTS (
                SELECT 1
                FROM document_categories AS primary_dc
                JOIN categories AS primary_cat ON primary_cat.id = primary_dc.category_id
                WHERE primary_dc.document_id = documents.id
                  AND primary_dc.is_primary = 1
                  AND primary_cat.name = ?
            )
            """
        )
        params.append(primary_category)
    params.append(limit)

    with closing(connect(db_path)) as conn:
        return conn.execute(
            f"""
            SELECT
                documents.id AS document_id,
                documents.doc_type,
                documents.platform,
                documents.url,
                tags.name AS tag,
                document_tags.confidence,
                substr(replace(replace(documents.text_content, char(10), ' '), char(13), ' '), 1, 200) AS preview
            FROM document_tags
            JOIN tags ON tags.id = document_tags.tag_id
            JOIN documents ON documents.id = document_tags.document_id
            WHERE {' AND '.join(where)}
            ORDER BY document_tags.confidence DESC, documents.id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()


def format_tag_summary(counts: list[sqlite3.Row], samples: list[sqlite3.Row]) -> str:
    lines = ["tag summary:"]
    for row in counts:
        lines.append(f"  - {row['name']}: {row['document_count']} documents")
    lines.append("")
    lines.append("sample tagged documents:")
    if not samples:
        lines.append("  - none")
    for row in samples:
        lines.extend(_format_tag_row(row))
    return "\n".join(lines)


def format_tag_inspection(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return "No tagged documents found."
    blocks = ["\n".join(_format_tag_row(row)) for row in rows]
    return "\n\n".join(blocks)


def _tag_document(row: sqlite3.Row) -> list[tuple[str, float]]:
    text = _combined_text(row)
    scores: dict[str, float] = {tag: 0.0 for tag in INITIAL_TAGS}
    for tag, signals in TAG_SIGNALS.items():
        for signal in signals:
            if signal in text:
                scores[tag] += 1.0 if " " not in signal else 1.5
    _adjust_specific_scores(scores, text)

    categories = [name for name in str(row["categories"] or "").split(",") if name]
    for category in categories:
        for tag in CATEGORY_TAGS.get(category, ()):
            scores[tag] += 1.25

    if row["platform"] == "github":
        scores["repo"] += 1.5
    if row["doc_type"] in {"tweet", "quoted_tweet", "linked_tweet"}:
        scores["agents"] += 0.25

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    assignments = [
        (tag, _confidence(score))
        for tag, score in ranked
        if score >= 1.0
    ]
    return assignments[:6]


def _adjust_specific_scores(scores: dict[str, float], text: str) -> None:
    if "hook" in text and not any(
        phrase in text
        for phrase in (
            "hooks",
            "lifecycle hook",
            "pre-tool",
            "post-tool",
            "callback",
            "webhook",
            "event hook",
            "pre execution",
            "post execution",
        )
    ):
        scores["hooks"] = 0.0
    if "memory" in text and not any(
        phrase in text
        for phrase in (
            "persistent memory",
            "agent memory",
            "memory system",
            "long-term memory",
            "context memory",
            "remember",
            "obsidian vault",
        )
    ):
        scores["memory"] = min(scores["memory"], 0.75)
    if "environment" in text and not any(
        phrase in text
        for phrase in (
            "test harness",
            "evaluation harness",
            "agent environment",
            "benchmark harness",
            "gym-anything",
        )
    ):
        scores["harness"] = min(scores["harness"], 0.75)


def _combined_text(row: sqlite3.Row) -> str:
    parts = [
        row["doc_type"],
        row["platform"],
        row["title"],
        row["summary_text"],
        row["text_content"],
        row["categories"],
        _metadata_text(row["metadata_json"]),
    ]
    return " ".join(str(part or "") for part in parts).casefold()


def _metadata_text(metadata_json: object) -> str:
    if not metadata_json:
        return ""
    texts = []
    for item in str(metadata_json).split(","):
        try:
            texts.append(json.dumps(json.loads(item), ensure_ascii=False))
        except json.JSONDecodeError:
            texts.append(item)
    return " ".join(texts)


def _format_tag_row(row: sqlite3.Row) -> list[str]:
    return [
        f"document_id: {row['document_id']}",
        f"  tag: {row['tag']} (confidence={row['confidence']:.2f})",
        f"  doc_type: {row['doc_type']}",
        f"  platform: {row['platform']}",
        f"  url: {row['url'] or '-'}" if "url" in row.keys() else "",
        f"  preview: {row['preview'] or '-'}",
    ]


def _confidence(score: float) -> float:
    return max(0.35, min(0.95, 0.35 + score * 0.12))


def _tag_ids(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute("SELECT id, name FROM tags").fetchall()
    return {row["name"]: int(row["id"]) for row in rows}


def _delete_stale_assignments(
    conn: sqlite3.Connection,
    document_id: int,
    assignments: list[tuple[str, float]],
    tag_ids: dict[str, int],
) -> None:
    keep_ids = [tag_ids[tag_name] for tag_name, _confidence in assignments]
    if keep_ids:
        placeholders = ", ".join("?" for _ in keep_ids)
        conn.execute(
            f"""
            DELETE FROM document_tags
            WHERE document_id = ?
              AND tag_id NOT IN ({placeholders})
            """,
            (document_id, *keep_ids),
        )
    else:
        conn.execute("DELETE FROM document_tags WHERE document_id = ?", (document_id,))


def _count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])
