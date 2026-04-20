"""Incremental pipeline orchestration for daily link processing."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .categories import ClassificationResult, classify_documents
from .db import LINK_PLATFORMS, connect, init_db
from .document_quality import MarkDuplicateResult, MarkNoisyResult
from .document_quality import mark_duplicate_documents, mark_noisy_documents
from .fetcher import FetchSummary, fetch_non_x_links
from .importer import ImportSummary, import_links
from .scoring import ScoreDocumentsResult, score_document_ids, score_documents
from .semantic import BackfillSummary, backfill_documents
from .semantic_enrichment import EnrichLinksSummary, enrich_links
from .tags import TagDocumentsResult, tag_documents

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PipelineStepResult:
    name: str
    counts: dict[str, int] = field(default_factory=dict)
    link_ids: tuple[int, ...] = ()
    document_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class PipelineRunResult:
    name: str
    steps: tuple[PipelineStepResult, ...]


def run_daily_update(
    db_path: Path | str,
    input_path: Path | str | None,
    input_dir: Path | str,
    cache_dir: Path | str,
    limit: int | None = None,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
    strict_new_only: bool = False,
) -> PipelineRunResult:
    """Run the incremental daily pipeline without disturbing processed rows."""
    input_file = Path(input_path) if input_path else latest_whatsapp_export(input_dir)
    steps: list[PipelineStepResult] = []
    mode = "strict-new-only" if strict_new_only else "backlog-aware"

    import_step = run_import_step(db_path=db_path, input_path=input_file)
    steps.append(import_step)
    mode_step = _daily_mode_step(
        db_path=db_path,
        mode=mode,
        newly_inserted_link_ids=import_step.link_ids,
        strict_new_only=strict_new_only,
    )
    steps.append(mode_step)
    LOGGER.info(
        "Daily update mode=%s newly_inserted_links=%s old_backlog_rows_skipped=%s",
        mode,
        mode_step.counts["newly_inserted_links"],
        mode_step.counts["old_backlog_rows_skipped"],
    )
    fetch_link_ids = import_step.link_ids if strict_new_only else None

    fetch_step = run_fetch_step(
        db_path=db_path,
        cache_dir=cache_dir,
        limit=limit,
        retry_failed=True,
        refresh=False,
        timeout=timeout,
        retries=retries,
        retry_delay=retry_delay,
        link_ids=fetch_link_ids,
    )
    steps.append(fetch_step)

    semantic_step = run_semantic_step(db_path=db_path, link_ids=fetch_step.link_ids)
    steps.append(semantic_step)

    enrichment_step = run_enrichment_step(
        db_path=db_path,
        cache_dir=cache_dir,
        source_document_ids=semantic_step.document_ids,
        timeout=timeout,
        retries=retries,
        retry_delay=retry_delay,
    )
    steps.append(enrichment_step)

    changed_document_ids = _documents_for_links(db_path, fetch_step.link_ids)
    quality_step = run_quality_step(db_path=db_path, document_ids=changed_document_ids)
    steps.append(quality_step)
    if strict_new_only:
        classification_ids = changed_document_ids
    else:
        classification_ids = tuple(
            sorted(set(changed_document_ids) | set(_unclassified_document_ids(db_path)))
        )
    classification_step = run_classification_step(
        db_path=db_path,
        document_ids=classification_ids,
        unclassified_only=True,
    )
    steps.append(classification_step)
    if strict_new_only:
        tagging_ids = changed_document_ids
    else:
        tagging_ids = tuple(
            sorted(set(changed_document_ids) | set(_untagged_document_ids(db_path)))
        )
    tagging_step = run_tagging_step(
        db_path=db_path,
        document_ids=tagging_ids,
        untagged_only=True,
    )
    steps.append(tagging_step)
    if strict_new_only:
        scoring_ids = changed_document_ids
    else:
        scoring_ids = tuple(
            sorted(set(changed_document_ids) | set(_unscored_document_ids(db_path)))
        )
    scoring_step = run_scoring_step(db_path=db_path, document_ids=scoring_ids)
    steps.append(scoring_step)

    return PipelineRunResult(name=f"daily-update:{mode}", steps=tuple(steps))


def run_full_rebuild(
    db_path: Path | str,
    input_path: Path | str | None,
    input_dir: Path | str,
    cache_dir: Path | str,
    limit: int | None = None,
    platform: str | None = None,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
) -> PipelineRunResult:
    """Run an explicit full refresh path for major rebuilds."""
    input_file = Path(input_path) if input_path else latest_whatsapp_export(input_dir)
    steps: list[PipelineStepResult] = []
    steps.append(run_import_step(db_path=db_path, input_path=input_file))
    fetch_step = run_fetch_step(
        db_path=db_path,
        cache_dir=cache_dir,
        limit=limit,
        platform=platform,
        retry_failed=True,
        refresh=True,
        timeout=timeout,
        retries=retries,
        retry_delay=retry_delay,
    )
    steps.append(fetch_step)
    steps.append(run_semantic_step(db_path=db_path))
    steps.append(
        run_enrichment_step(
            db_path=db_path,
            cache_dir=cache_dir,
            timeout=timeout,
            retries=retries,
            retry_delay=retry_delay,
        )
    )
    steps.append(run_quality_step(db_path=db_path))
    steps.append(run_classification_step(db_path=db_path))
    steps.append(run_tagging_step(db_path=db_path))
    steps.append(run_scoring_step(db_path=db_path))
    return PipelineRunResult(name="full-rebuild", steps=tuple(steps))


def refresh_category(
    db_path: Path | str,
    category: str,
) -> PipelineRunResult:
    """Rerun downstream processing for documents currently assigned to one category."""
    document_ids = _documents_for_category(db_path, category)
    steps = (
        run_quality_step(db_path=db_path, document_ids=document_ids),
        run_classification_step(db_path=db_path, document_ids=document_ids),
        run_tagging_step(db_path=db_path, document_ids=document_ids),
        run_scoring_step(db_path=db_path, category=category, document_ids=document_ids),
    )
    return PipelineRunResult(name=f"refresh-category:{category}", steps=steps)


def refresh_platform(
    db_path: Path | str,
    cache_dir: Path | str,
    platform: str,
    limit: int | None = None,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
) -> PipelineRunResult:
    """Rerun platform-specific fetching and downstream processing."""
    if platform not in LINK_PLATFORMS:
        raise ValueError(f"unsupported platform: {platform}")
    steps: list[PipelineStepResult] = []
    fetch_step = run_fetch_step(
        db_path=db_path,
        cache_dir=cache_dir,
        limit=limit,
        platform=platform,
        retry_failed=True,
        refresh=True,
        timeout=timeout,
        retries=retries,
        retry_delay=retry_delay,
    )
    steps.append(fetch_step)
    semantic_step = run_semantic_step(db_path=db_path, link_ids=fetch_step.link_ids)
    steps.append(semantic_step)
    steps.append(
        run_enrichment_step(
            db_path=db_path,
            cache_dir=cache_dir,
            source_document_ids=semantic_step.document_ids,
            timeout=timeout,
            retries=retries,
            retry_delay=retry_delay,
        )
    )
    document_ids = _documents_for_links(db_path, fetch_step.link_ids)
    steps.append(run_quality_step(db_path=db_path, document_ids=document_ids))
    steps.append(run_classification_step(db_path=db_path, document_ids=document_ids))
    steps.append(run_tagging_step(db_path=db_path, document_ids=document_ids))
    steps.append(run_scoring_step(db_path=db_path, document_ids=document_ids))
    return PipelineRunResult(name=f"refresh-platform:{platform}", steps=tuple(steps))


def run_import_step(db_path: Path | str, input_path: Path | str) -> PipelineStepResult:
    """Import and deduplicate links, returning inserted link ids."""
    def execute() -> tuple[ImportSummary, tuple[int, ...]]:
        before_ids = _link_ids(db_path)
        summary = import_links(input_path=input_path, db_path=db_path)
        after_ids = _link_ids(db_path)
        inserted_ids = tuple(sorted(after_ids - before_ids))
        return summary, inserted_ids

    summary, inserted_ids = _logged_step("import", execute)
    return PipelineStepResult(
        name="import",
        counts={
            "rows_read": summary.rows_read,
            "inserted": summary.inserted,
            "duplicates": summary.duplicates,
            "invalid": summary.invalid,
        },
        link_ids=inserted_ids,
    )


def _daily_mode_step(
    db_path: Path | str,
    mode: str,
    newly_inserted_link_ids: tuple[int, ...],
    strict_new_only: bool,
) -> PipelineStepResult:
    pending_fetch_backlog = _pending_fetch_link_ids(
        db_path,
        exclude_link_ids=newly_inserted_link_ids,
    )
    unclassified_backlog = _unclassified_document_ids(db_path)
    untagged_backlog = _untagged_document_ids(db_path)
    unscored_backlog = _unscored_document_ids(db_path)
    old_backlog_rows_skipped = 0
    if strict_new_only:
        old_backlog_rows_skipped = (
            len(pending_fetch_backlog)
            + len(unclassified_backlog)
            + len(untagged_backlog)
            + len(unscored_backlog)
        )
    return PipelineStepResult(
        name=f"mode:{mode}",
        counts={
            "backlog_aware": 0 if strict_new_only else 1,
            "strict_new_only": 1 if strict_new_only else 0,
            "newly_inserted_links": len(newly_inserted_link_ids),
            "old_pending_fetch_links_skipped": len(pending_fetch_backlog)
            if strict_new_only
            else 0,
            "old_unclassified_docs_skipped": len(unclassified_backlog)
            if strict_new_only
            else 0,
            "old_untagged_docs_skipped": len(untagged_backlog)
            if strict_new_only
            else 0,
            "old_unscored_docs_skipped": len(unscored_backlog)
            if strict_new_only
            else 0,
            "old_backlog_rows_skipped": old_backlog_rows_skipped,
        },
        link_ids=newly_inserted_link_ids,
    )


def run_fetch_step(
    db_path: Path | str,
    cache_dir: Path | str,
    limit: int | None = None,
    platform: str | None = None,
    retry_failed: bool = False,
    refresh: bool = False,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
    link_ids: list[int] | tuple[int, ...] | None = None,
) -> PipelineStepResult:
    """Fetch pending or explicitly refreshed links."""
    def execute() -> FetchSummary:
        return fetch_non_x_links(
            db_path=db_path,
            cache_dir=cache_dir,
            limit=limit,
            platform=platform,
            retry_failed=retry_failed,
            refresh=refresh,
            timeout=timeout,
            retries=retries,
            retry_delay=retry_delay,
            link_ids=list(link_ids) if link_ids is not None else None,
        )

    summary = _logged_step("fetch", execute)
    succeeded_ids = tuple(
        result.link_id for result in summary.results if result.status == "success"
    )
    return PipelineStepResult(
        name="fetch",
        counts={
            "selected": summary.selected,
            "succeeded": summary.succeeded,
            "failed": summary.failed,
            "skipped": summary.skipped,
        },
        link_ids=succeeded_ids,
    )


def run_enrichment_step(
    db_path: Path | str,
    cache_dir: Path | str,
    timeout: int = 30,
    retries: int = 3,
    retry_delay: int = 1,
    source_document_ids: list[int] | tuple[int, ...] | None = None,
) -> PipelineStepResult:
    """Create linked-document relations from newly changed tweet documents."""
    def execute() -> EnrichLinksSummary:
        return enrich_links(
            db_path=db_path,
            cache_dir=cache_dir,
            timeout=timeout,
            retries=retries,
            retry_delay=retry_delay,
            source_document_ids=source_document_ids,
        )

    summary = _logged_step("enrichment", execute)
    return PipelineStepResult(
        name="enrichment",
        counts={
            "new_links": summary.new_links,
            "fetched_links": summary.fetched_links,
            "new_documents": summary.new_documents,
            "new_relations": summary.new_relations,
        },
    )


def run_semantic_step(
    db_path: Path | str,
    link_ids: list[int] | tuple[int, ...] | None = None,
) -> PipelineStepResult:
    """Backfill semantic documents and relations for fetched rows."""
    before_ids = _document_ids(db_path)

    def execute() -> BackfillSummary:
        return backfill_documents(db_path=db_path, link_ids=link_ids)

    summary = _logged_step("semantic", execute)
    after_ids = _document_ids(db_path)
    changed_ids = tuple(sorted(after_ids - before_ids))
    if link_ids is not None:
        changed_ids = tuple(sorted(set(changed_ids) | set(_documents_for_links(db_path, link_ids))))
    return PipelineStepResult(
        name="semantic",
        counts={
            "documents": summary.documents,
            "relations": summary.relations,
            "metadata": summary.metadata,
        },
        link_ids=tuple(link_ids or ()),
        document_ids=changed_ids,
    )


def run_quality_step(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
) -> PipelineStepResult:
    """Mark noisy and duplicate documents, scoped when document ids are provided."""
    def execute() -> tuple[MarkNoisyResult, MarkDuplicateResult]:
        noisy = mark_noisy_documents(db_path, document_ids=document_ids)
        duplicate = mark_duplicate_documents(db_path, document_ids=document_ids)
        return noisy, duplicate

    noisy, duplicate = _logged_step("quality", execute)
    return PipelineStepResult(
        name="quality",
        counts={
            "reviewed": noisy.reviewed,
            "marked_weak": noisy.marked_weak,
            "duplicate_groups": duplicate.duplicate_groups,
            "duplicates_marked": duplicate.documents_marked,
        },
        document_ids=tuple(document_ids or ()),
    )


def run_classification_step(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
    unclassified_only: bool = False,
) -> PipelineStepResult:
    """Classify new or selected semantic documents."""
    def execute() -> ClassificationResult:
        return classify_documents(
            db_path,
            document_ids=document_ids,
            unclassified_only=unclassified_only,
        )

    result = _logged_step("classification", execute)
    return PipelineStepResult(
        name="classification",
        counts={
            "documents_classified": result.documents_classified,
            "assignments_added": result.assignments_added,
            "assignments_total": result.assignments_total,
        },
        document_ids=tuple(document_ids or ()),
    )


def run_tagging_step(
    db_path: Path | str,
    document_ids: list[int] | tuple[int, ...] | None = None,
    untagged_only: bool = False,
) -> PipelineStepResult:
    """Tag new or selected semantic documents."""
    def execute() -> TagDocumentsResult:
        return tag_documents(
            db_path,
            document_ids=document_ids,
            untagged_only=untagged_only,
        )

    result = _logged_step("tagging", execute)
    return PipelineStepResult(
        name="tagging",
        counts={
            "documents_tagged": result.documents_tagged,
            "assignments_added": result.assignments_added,
            "assignments_total": result.assignments_total,
        },
        document_ids=tuple(document_ids or ()),
    )


def run_scoring_step(
    db_path: Path | str,
    category: str | None = None,
    document_ids: list[int] | tuple[int, ...] | None = None,
) -> PipelineStepResult:
    """Score new, changed, selected, or category-scoped documents."""
    def execute() -> ScoreDocumentsResult:
        if document_ids is not None:
            return score_document_ids(db_path, tuple(document_ids))
        return score_documents(
            db_path,
            category=category,
            primary_only=bool(category),
            clean_only=True,
        )

    result = _logged_step("scoring", execute)
    return PipelineStepResult(
        name="scoring",
        counts={
            "documents_scored": result.documents_scored,
            "scores_added": result.scores_added,
            "scores_total": result.scores_total,
        },
        document_ids=tuple(document_ids or ()),
    )


def latest_whatsapp_export(input_dir: Path | str) -> Path:
    """Return the newest JSONL WhatsApp export from an input directory."""
    directory = Path(input_dir)
    candidates = sorted(
        directory.glob("*.jsonl"),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(f"no JSONL exports found in {directory}")
    return candidates[0]


def format_pipeline_result(result: PipelineRunResult) -> str:
    """Format a pipeline result for CLI output."""
    lines = [f"pipeline: {result.name}"]
    for step in result.steps:
        lines.append(f"step: {step.name}")
        for key, value in step.counts.items():
            lines.append(f"  {key}: {value}")
        if step.link_ids:
            lines.append(f"  link_ids: {_format_ids(step.link_ids)}")
        if step.document_ids:
            lines.append(f"  document_ids: {_format_ids(step.document_ids)}")
    return "\n".join(lines)


def configure_logging(verbose: bool = False) -> None:
    """Configure default pipeline logging for CLI commands."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _logged_step(name: str, func: Callable[[], Any]) -> Any:
    LOGGER.info("Starting pipeline step: %s", name)
    try:
        result = func()
    except Exception:
        LOGGER.exception("Pipeline step failed: %s", name)
        raise
    LOGGER.info("Finished pipeline step: %s counts=%s", name, _result_counts(result))
    return result


def _result_counts(result: Any) -> dict[str, int]:
    if isinstance(result, tuple):
        counts: dict[str, int] = {}
        for item in result:
            counts.update(_result_counts(item))
        return counts
    if hasattr(result, "__dataclass_fields__"):
        return {
            name: value
            for name, value in result.__dict__.items()
            if isinstance(value, int)
        }
    return {}


def _link_ids(db_path: Path | str) -> set[int]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute("SELECT id FROM links").fetchall()
    return {int(row["id"]) for row in rows}


def _document_ids(db_path: Path | str) -> set[int]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute("SELECT id FROM documents").fetchall()
    return {int(row["id"]) for row in rows}


def _documents_for_links(
    db_path: Path | str,
    link_ids: list[int] | tuple[int, ...],
) -> tuple[int, ...]:
    if not link_ids:
        return ()
    init_db(db_path)
    placeholders = ", ".join("?" for _link_id in link_ids)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            f"""
            SELECT id
            FROM documents
            WHERE source_link_id IN ({placeholders})
            ORDER BY id
            """,
            tuple(link_ids),
        ).fetchall()
    return tuple(int(row["id"]) for row in rows)


def _documents_for_category(db_path: Path | str, category: str) -> tuple[int, ...]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT documents.id
            FROM documents
            JOIN document_categories ON document_categories.document_id = documents.id
            JOIN categories ON categories.id = document_categories.category_id
            WHERE categories.name = ?
            ORDER BY documents.id
            """,
            (category,),
        ).fetchall()
    return tuple(int(row["id"]) for row in rows)


def _pending_fetch_link_ids(
    db_path: Path | str,
    exclude_link_ids: tuple[int, ...] = (),
) -> tuple[int, ...]:
    init_db(db_path)
    exclude = set(exclude_link_ids)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT links.id
            FROM links
            LEFT JOIN link_fetches AS fetch ON fetch.link_id = links.id
            WHERE fetch.link_id IS NULL
               OR fetch.fetch_status = 'failed'
            ORDER BY links.id
            """
        ).fetchall()
    return tuple(int(row["id"]) for row in rows if int(row["id"]) not in exclude)


def _unclassified_document_ids(db_path: Path | str) -> tuple[int, ...]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT documents.id
            FROM documents
            WHERE NOT EXISTS (
                SELECT 1
                FROM document_categories
                WHERE document_categories.document_id = documents.id
            )
            ORDER BY documents.id
            """
        ).fetchall()
    return tuple(int(row["id"]) for row in rows)


def _untagged_document_ids(db_path: Path | str) -> tuple[int, ...]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT documents.id
            FROM documents
            WHERE NOT EXISTS (
                SELECT 1
                FROM document_tags
                WHERE document_tags.document_id = documents.id
            )
            ORDER BY documents.id
            """
        ).fetchall()
    return tuple(int(row["id"]) for row in rows)


def _unscored_document_ids(db_path: Path | str) -> tuple[int, ...]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT documents.id
            FROM documents
            WHERE NOT EXISTS (
                SELECT 1
                FROM document_scores
                WHERE document_scores.document_id = documents.id
            )
            ORDER BY documents.id
            """
        ).fetchall()
    return tuple(int(row["id"]) for row in rows)


def _format_ids(ids: tuple[int, ...]) -> str:
    return ", ".join(str(item) for item in ids)
