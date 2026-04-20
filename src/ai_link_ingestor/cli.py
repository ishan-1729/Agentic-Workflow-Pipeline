"""Command line interface for link ingestion."""

from __future__ import annotations

import argparse
from pathlib import Path

from .categories import (
    category_summary,
    classify_documents,
    format_category_inspection,
    format_category_summary,
    inspect_categories,
    inspect_uncertain_categories,
    seed_categories,
)
from .candidate_groups import (
    format_candidate_groups,
    format_promotion_candidates,
    format_promotion_result,
    format_ranking_gaps,
    format_unscored_candidates,
    inspect_candidate_groups,
    inspect_promotion_candidates,
    inspect_unscored_candidates,
    promote_ranking_candidates,
    ranking_gaps,
)
from .db import LINK_PLATFORMS, init_db
from .document_quality import (
    format_duplicate_documents,
    format_document_quality,
    inspect_duplicate_documents,
    inspect_document_quality,
    mark_duplicate_documents,
    mark_noisy_documents,
)
from .exports import DEFAULT_EXPORT_DIR, export_github_jsonl, export_jsonl, export_markdown
from .fetcher import fetch_non_x_links
from .github_quality import (
    format_github_quality_rows,
    format_github_quality_summary,
    github_quality_summary,
    list_clean_github_rows,
    list_noisy_github_rows,
)
from .importer import import_links
from .inspector import format_fetch_rows, inspect_fetches
from .pipeline import (
    configure_logging,
    format_pipeline_result,
    refresh_category,
    refresh_platform,
    run_daily_update,
    run_full_rebuild,
)
from .semantic import (
    backfill_documents,
    format_document_relations,
    format_documents,
    format_semantic_summary,
    get_semantic_summary,
    inspect_document_relations,
    inspect_documents,
)
from .semantic_enrichment import enrich_links, sample_enriched_relations
from .scoring import (
    format_scores,
    format_top_items,
    inspect_scores,
    score_documents,
    top_items,
)
from .summary import format_summary, get_summary
from .tags import (
    format_tag_inspection,
    format_tag_summary,
    inspect_tags,
    seed_tags,
    tag_documents,
    tag_summary,
)
from .workflows import (
    DEFAULT_WORKFLOW_OUTPUT_PATH,
    extract_workflows,
    extract_top_workflows,
    format_workflows,
    inspect_workflows,
)

DEFAULT_DB_PATH = Path("data/links.sqlite3")
DEFAULT_INPUT_PATH = Path("data/input/whatsapp_links.jsonl")
DEFAULT_CACHE_DIR = Path("data/cache")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-link-ingestor",
        description="Initialize SQLite and import normalized WhatsApp links.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-db", help="Create the SQLite schema.")
    init_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    init_parser.set_defaults(func=_handle_init_db)

    import_parser = subparsers.add_parser(
        "import-links",
        help="Import, normalize, and deduplicate links from JSONL.",
    )
    import_parser.add_argument(
        "--input-path",
        type=Path,
        default=DEFAULT_INPUT_PATH,
        help=f"Input JSONL path. Default: {DEFAULT_INPUT_PATH}",
    )
    import_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    import_parser.set_defaults(func=_handle_import_links)

    fetch_parser = subparsers.add_parser(
        "fetch",
        help="Fetch and extract pending links.",
    )
    fetch_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    fetch_parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Raw HTML cache directory. Default: {DEFAULT_CACHE_DIR}",
    )
    fetch_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of links to fetch.",
    )
    fetch_parser.add_argument(
        "--platform",
        choices=list(LINK_PLATFORMS),
        default=None,
        help="Only fetch pending links for one platform.",
    )
    fetch_parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry links whose latest fetch status is failed.",
    )
    fetch_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Re-fetch rows even if they already have a fetch result.",
    )
    fetch_parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Seconds to wait for each request. Default: 30",
    )
    fetch_parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Scrapling retry attempts per request. Default: 3",
    )
    fetch_parser.add_argument(
        "--retry-delay",
        type=int,
        default=1,
        help="Seconds between Scrapling retries. Default: 1",
    )
    fetch_parser.set_defaults(func=_handle_fetch)

    inspect_parser = subparsers.add_parser(
        "inspect-fetches",
        help="Show the most recent fetched rows.",
    )
    inspect_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    inspect_parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Maximum number of fetched rows to show. Default: 5",
    )
    inspect_parser.add_argument(
        "--platform",
        choices=list(LINK_PLATFORMS),
        default=None,
        help="Only inspect fetched rows for one platform.",
    )
    inspect_parser.set_defaults(func=_handle_inspect_fetches)

    daily_parser = subparsers.add_parser(
        "run-daily-update",
        help="Run the incremental daily ingestion pipeline.",
    )
    _add_pipeline_common_args(daily_parser)
    daily_parser.add_argument(
        "--strict-new-only",
        action="store_true",
        help="Process only links newly inserted by this import and skip older backlog rows.",
    )
    daily_parser.set_defaults(func=_handle_run_daily_update)

    full_rebuild_parser = subparsers.add_parser(
        "run-full-rebuild",
        help="Run an explicit full refresh pipeline.",
    )
    _add_pipeline_common_args(full_rebuild_parser)
    full_rebuild_parser.add_argument(
        "--platform",
        choices=list(LINK_PLATFORMS),
        default=None,
        help="Only refresh one platform during fetch.",
    )
    full_rebuild_parser.set_defaults(func=_handle_run_full_rebuild)

    refresh_category_parser = subparsers.add_parser(
        "refresh-category",
        help="Rerun downstream processing for one category.",
    )
    refresh_category_parser.add_argument(
        "category",
        help="Category name to refresh.",
    )
    refresh_category_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    refresh_category_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug pipeline logging.",
    )
    refresh_category_parser.set_defaults(func=_handle_refresh_category)

    refresh_platform_parser = subparsers.add_parser(
        "refresh-platform",
        help="Re-fetch one platform and rerun downstream processing.",
    )
    refresh_platform_parser.add_argument(
        "platform",
        choices=list(LINK_PLATFORMS),
        help="Platform to refresh.",
    )
    refresh_platform_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    _add_pipeline_runtime_args(refresh_platform_parser)
    refresh_platform_parser.set_defaults(func=_handle_refresh_platform)

    summary_parser = subparsers.add_parser(
        "summary",
        help="Print ingestion and fetch summary counts.",
    )
    summary_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    summary_parser.set_defaults(func=_handle_summary)

    export_jsonl_parser = subparsers.add_parser(
        "export-jsonl",
        help="Export all fetched records to JSONL.",
    )
    export_jsonl_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    export_jsonl_parser.add_argument(
        "--output-path",
        type=Path,
        default=DEFAULT_EXPORT_DIR / "links.jsonl",
        help=f"Output JSONL path. Default: {DEFAULT_EXPORT_DIR / 'links.jsonl'}",
    )
    export_jsonl_parser.set_defaults(func=_handle_export_jsonl)

    export_markdown_parser = subparsers.add_parser(
        "export-markdown",
        help="Export all fetched records to Markdown.",
    )
    export_markdown_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    export_markdown_parser.add_argument(
        "--output-path",
        type=Path,
        default=DEFAULT_EXPORT_DIR / "links.md",
        help=f"Output Markdown path. Default: {DEFAULT_EXPORT_DIR / 'links.md'}",
    )
    export_markdown_parser.set_defaults(func=_handle_export_markdown)

    export_github_parser = subparsers.add_parser(
        "export-github",
        help="Export meaningful GitHub repository content to JSONL.",
    )
    export_github_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    export_github_parser.add_argument(
        "--output-path",
        type=Path,
        default=DEFAULT_EXPORT_DIR / "github_repos.jsonl",
        help=f"Output JSONL path. Default: {DEFAULT_EXPORT_DIR / 'github_repos.jsonl'}",
    )
    export_github_parser.set_defaults(func=_handle_export_github)

    extract_workflows_parser = subparsers.add_parser(
        "extract-workflows",
        help="Use an LLM to extract structured AI workflow entries.",
    )
    extract_workflows_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    extract_workflows_parser.add_argument(
        "--input-jsonl",
        type=Path,
        default=None,
        help="Read fetched records from exported JSONL instead of SQLite.",
    )
    extract_workflows_parser.add_argument(
        "--output-path",
        type=Path,
        default=DEFAULT_WORKFLOW_OUTPUT_PATH,
        help=f"Output workflow JSONL path. Default: {DEFAULT_WORKFLOW_OUTPUT_PATH}",
    )
    extract_workflows_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of records to extract.",
    )
    extract_workflows_parser.add_argument(
        "--platform",
        choices=list(LINK_PLATFORMS),
        default=None,
        help="Only extract workflows for one platform.",
    )
    extract_workflows_parser.set_defaults(func=_handle_extract_workflows)

    extract_top_workflows_parser = subparsers.add_parser(
        "extract-top-workflows",
        help="Extract workflows from top-ranked semantic documents.",
    )
    extract_top_workflows_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    extract_top_workflows_parser.add_argument(
        "--category",
        default=None,
        help="Only extract workflows for one category.",
    )
    extract_top_workflows_parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of top documents. Default: 10",
    )
    extract_top_workflows_parser.add_argument(
        "--min-score",
        type=float,
        default=0.6,
        help="Minimum overall document score. Default: 0.6",
    )
    extract_top_workflows_parser.add_argument(
        "--primary-only",
        action="store_true",
        default=True,
        help="Only use primary category assignments. Enabled by default.",
    )
    extract_top_workflows_parser.add_argument(
        "--include-secondary",
        action="store_true",
        help="Allow secondary category assignments.",
    )
    extract_top_workflows_parser.add_argument(
        "--exclude-weak",
        action="store_true",
        default=True,
        help="Exclude weak/noisy documents. Enabled by default.",
    )
    extract_top_workflows_parser.add_argument(
        "--include-weak",
        action="store_true",
        help="Include weak/noisy documents.",
    )
    extract_top_workflows_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Re-extract workflows even if workflow_entries already exist.",
    )
    extract_top_workflows_parser.set_defaults(func=_handle_extract_top_workflows)

    inspect_workflows_parser = subparsers.add_parser(
        "inspect-workflows",
        help="Inspect extracted workflow entries.",
    )
    inspect_workflows_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    inspect_workflows_parser.add_argument(
        "--category",
        default=None,
        help="Only show workflows for documents assigned to this category.",
    )
    inspect_workflows_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of workflows to show. Default: 20",
    )
    inspect_workflows_parser.set_defaults(func=_handle_inspect_workflows)

    noisy_github_parser = subparsers.add_parser(
        "list-noisy-github",
        help="List GitHub rows whose raw or clean text still looks noisy.",
    )
    noisy_github_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    noisy_github_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of rows to show. Default: 20",
    )
    noisy_github_parser.set_defaults(func=_handle_list_noisy_github)

    clean_github_parser = subparsers.add_parser(
        "list-clean-github",
        help="List GitHub rows with usable cleaned repository text.",
    )
    clean_github_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    clean_github_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of rows to show. Default: 20",
    )
    clean_github_parser.set_defaults(func=_handle_list_clean_github)

    github_quality_parser = subparsers.add_parser(
        "github-quality-summary",
        help="Print GitHub extraction quality summary.",
    )
    github_quality_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    github_quality_parser.set_defaults(func=_handle_github_quality_summary)

    backfill_parser = subparsers.add_parser(
        "backfill-documents",
        help="Populate semantic document tables from fetched operational rows.",
    )
    backfill_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    backfill_parser.set_defaults(func=_handle_backfill_documents)

    semantic_summary_parser = subparsers.add_parser(
        "semantic-summary",
        help="Print semantic layer summary counts.",
    )
    semantic_summary_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    semantic_summary_parser.set_defaults(func=_handle_semantic_summary)

    documents_parser = subparsers.add_parser(
        "inspect-documents",
        help="Inspect semantic documents.",
    )
    documents_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    documents_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of documents to show. Default: 20",
    )
    documents_parser.add_argument(
        "--platform",
        choices=list(LINK_PLATFORMS),
        default=None,
        help="Only show semantic documents for one platform.",
    )
    documents_parser.add_argument(
        "--doc-type",
        default=None,
        help="Only show semantic documents for one doc_type.",
    )
    documents_parser.set_defaults(func=_handle_inspect_documents)

    relations_parser = subparsers.add_parser(
        "inspect-document-relations",
        help="Inspect semantic document relations.",
    )
    relations_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    relations_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of relations to show. Default: 20",
    )
    relations_parser.set_defaults(func=_handle_inspect_document_relations)

    enrich_links_parser = subparsers.add_parser(
        "enrich-links",
        help="Extract URLs from tweet documents, fetch missing links, and create semantic links_to relations.",
    )
    enrich_links_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    enrich_links_parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Raw content cache directory. Default: {DEFAULT_CACHE_DIR}",
    )
    enrich_links_parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Seconds to wait for each request. Default: 30",
    )
    enrich_links_parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Retry attempts per request. Default: 3",
    )
    enrich_links_parser.add_argument(
        "--retry-delay",
        type=int,
        default=1,
        help="Seconds between retries. Default: 1",
    )
    enrich_links_parser.add_argument(
        "--sample-limit",
        type=int,
        default=5,
        help="Number of sample relations to show. Default: 5",
    )
    enrich_links_parser.add_argument(
        "--max-iterations",
        type=int,
        default=5,
        help="Maximum enrichment passes before stopping. Default: 5",
    )
    enrich_links_parser.set_defaults(func=_handle_enrich_links)

    seed_categories_parser = subparsers.add_parser(
        "seed-categories",
        help="Seed initial semantic document categories.",
    )
    seed_categories_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    seed_categories_parser.set_defaults(func=_handle_seed_categories)

    classify_documents_parser = subparsers.add_parser(
        "classify-documents",
        help="Classify semantic documents into AI workflow categories.",
    )
    classify_documents_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    classify_documents_parser.set_defaults(func=_handle_classify_documents)

    category_summary_parser = subparsers.add_parser(
        "show-category-summary",
        help="Show document counts and samples by semantic category.",
    )
    category_summary_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    category_summary_parser.add_argument(
        "--exclude-weak",
        action="store_true",
        default=True,
        help="Exclude weak/noisy rows from sample documents. Enabled by default.",
    )
    category_summary_parser.add_argument(
        "--include-weak",
        action="store_true",
        help="Include weak/noisy rows in sample documents.",
    )
    category_summary_parser.add_argument(
        "--primary-only",
        action="store_true",
        help="Only include primary category assignments in sample documents.",
    )
    category_summary_parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Only include sample assignments with confidence at least this value.",
    )
    category_summary_parser.set_defaults(func=_handle_show_category_summary)

    seed_tags_parser = subparsers.add_parser(
        "seed-tags",
        help="Seed initial semantic document tags.",
    )
    seed_tags_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    seed_tags_parser.set_defaults(func=_handle_seed_tags)

    tag_documents_parser = subparsers.add_parser(
        "tag-documents",
        help="Assign rule-based tags to semantic documents.",
    )
    tag_documents_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    tag_documents_parser.set_defaults(func=_handle_tag_documents)

    tag_summary_parser = subparsers.add_parser(
        "show-tag-summary",
        help="Show document counts and samples by semantic tag.",
    )
    tag_summary_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    tag_summary_parser.add_argument(
        "--exclude-weak",
        action="store_true",
        default=True,
        help="Exclude weak/noisy documents from samples. Enabled by default.",
    )
    tag_summary_parser.add_argument(
        "--include-weak",
        action="store_true",
        help="Include weak/noisy documents in samples.",
    )
    tag_summary_parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Only include sample tag assignments with confidence at least this value.",
    )
    tag_summary_parser.set_defaults(func=_handle_show_tag_summary)

    inspect_tags_parser = subparsers.add_parser(
        "inspect-tags",
        help="Inspect documents assigned to tags.",
    )
    inspect_tags_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    inspect_tags_parser.add_argument(
        "--tag",
        default=None,
        help="Only show documents assigned to this tag.",
    )
    inspect_tags_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of documents to show. Default: 20",
    )
    inspect_tags_parser.add_argument(
        "--exclude-weak",
        action="store_true",
        help="Exclude weak/noisy documents.",
    )
    inspect_tags_parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Only show tag assignments with confidence at least this value.",
    )
    inspect_tags_parser.add_argument(
        "--primary-category",
        default=None,
        help="Only show documents whose primary category matches this value.",
    )
    inspect_tags_parser.set_defaults(func=_handle_inspect_tags)

    score_parser = subparsers.add_parser(
        "score-documents",
        help="Score clean semantic documents for ranking.",
    )
    _add_scoring_filters(score_parser)
    score_parser.set_defaults(func=_handle_score_documents)

    inspect_scores_parser = subparsers.add_parser(
        "inspect-scores",
        help="Inspect scored semantic documents.",
    )
    _add_scoring_filters(inspect_scores_parser)
    inspect_scores_parser.set_defaults(func=_handle_inspect_scores)

    top_items_parser = subparsers.add_parser(
        "top-items",
        help="Show top scored items for a category.",
    )
    _add_scoring_filters(top_items_parser)
    top_items_parser.set_defaults(func=_handle_top_items)

    candidate_groups_parser = subparsers.add_parser(
        "inspect-candidate-groups",
        help="Inspect canonical candidate groups for category ranking review.",
    )
    candidate_groups_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    candidate_groups_parser.add_argument(
        "--category",
        default=None,
        help="Only show groups containing documents assigned to this category.",
    )
    candidate_groups_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of groups to show. Default: 20",
    )
    candidate_groups_parser.add_argument(
        "--primary-only",
        action="store_true",
        default=True,
        help="Only match primary category assignments when filtering by category. Enabled by default.",
    )
    candidate_groups_parser.add_argument(
        "--include-secondary",
        action="store_true",
        help="Also match secondary category assignments when filtering by category.",
    )
    candidate_groups_parser.set_defaults(func=_handle_inspect_candidate_groups)

    ranking_gaps_parser = subparsers.add_parser(
        "ranking-gaps",
        help="Show category-level ranking readiness gaps.",
    )
    ranking_gaps_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    ranking_gaps_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of categories to show. Default: 20",
    )
    ranking_gaps_parser.set_defaults(func=_handle_ranking_gaps)

    promotion_inspect_parser = subparsers.add_parser(
        "inspect-promotion-candidates",
        help="Inspect durable secondary artifacts proposed for ranking promotion.",
    )
    promotion_inspect_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    promotion_inspect_parser.add_argument(
        "--category",
        default=None,
        help="Only show promotion candidates for one category.",
    )
    promotion_inspect_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of promotion candidates to show. Default: 20",
    )
    promotion_inspect_parser.set_defaults(func=_handle_inspect_promotion_candidates)

    promotion_parser = subparsers.add_parser(
        "promote-ranking-candidates",
        help="Score promotable durable artifacts without changing category assignments.",
    )
    promotion_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    promotion_parser.add_argument(
        "--category",
        default=None,
        help="Only process promotion candidates for one category.",
    )
    promotion_parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of promotion candidates to process. Default: 50",
    )
    promotion_parser.set_defaults(func=_handle_promote_ranking_candidates)

    unscored_parser = subparsers.add_parser(
        "inspect-unscored-candidates",
        help="Inspect candidate groups with missing score coverage.",
    )
    unscored_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    unscored_parser.add_argument(
        "--category",
        default=None,
        help="Only show unscored candidate groups for one category.",
    )
    unscored_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of groups to show. Default: 20",
    )
    unscored_parser.set_defaults(func=_handle_inspect_unscored_candidates)

    inspect_categories_parser = subparsers.add_parser(
        "inspect-categories",
        help="Inspect category assignments by document.",
    )
    inspect_categories_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    inspect_categories_parser.add_argument(
        "--category",
        default=None,
        help="Only show documents assigned to this category.",
    )
    inspect_categories_parser.add_argument(
        "--platform",
        choices=list(LINK_PLATFORMS),
        default=None,
        help="Only show documents for one platform.",
    )
    inspect_categories_parser.add_argument(
        "--doc-type",
        default=None,
        help="Only show documents for one doc_type.",
    )
    inspect_categories_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of documents to show. Default: 20",
    )
    inspect_categories_parser.add_argument(
        "--clean-only",
        action="store_true",
        help="Exclude documents marked weak/noisy.",
    )
    inspect_categories_parser.add_argument(
        "--exclude-weak",
        action="store_true",
        help="Exclude documents marked weak/noisy.",
    )
    inspect_categories_parser.add_argument(
        "--primary-only",
        action="store_true",
        help="Only match the primary category.",
    )
    inspect_categories_parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Only show documents whose primary category confidence is at least this value.",
    )
    inspect_categories_parser.set_defaults(func=_handle_inspect_categories)

    uncertain_categories_parser = subparsers.add_parser(
        "inspect-uncertain-categories",
        help="Inspect low-confidence or weak category assignments.",
    )
    uncertain_categories_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    uncertain_categories_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of documents to show. Default: 20",
    )
    uncertain_categories_parser.set_defaults(func=_handle_inspect_uncertain_categories)

    quality_parser = subparsers.add_parser(
        "inspect-document-quality",
        help="Inspect semantic document quality and primary category.",
    )
    quality_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    quality_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of documents to show. Default: 20",
    )
    quality_parser.add_argument(
        "--only-noisy",
        action="store_true",
        help="Only show documents marked weak/noisy.",
    )
    quality_parser.add_argument(
        "--clean-only",
        action="store_true",
        help="Only show documents not marked weak/noisy.",
    )
    quality_parser.set_defaults(func=_handle_inspect_document_quality)

    mark_noisy_parser = subparsers.add_parser(
        "mark-noisy-documents",
        help="Mark noisy/site-chrome semantic documents as weak.",
    )
    mark_noisy_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    mark_noisy_parser.set_defaults(func=_handle_mark_noisy_documents)

    duplicate_parser = subparsers.add_parser(
        "inspect-duplicate-documents",
        help="Inspect likely duplicate semantic documents.",
    )
    duplicate_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    duplicate_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of documents to show. Default: 20",
    )
    duplicate_parser.set_defaults(func=_handle_inspect_duplicate_documents)

    mark_duplicate_parser = subparsers.add_parser(
        "mark-duplicate-documents",
        help="Mark likely duplicate documents as weak without deleting rows.",
    )
    mark_duplicate_parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    mark_duplicate_parser.set_defaults(func=_handle_mark_duplicate_documents)

    return parser


def _add_scoring_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    parser.add_argument(
        "--category",
        default=None,
        help="Only include documents assigned to this category.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of documents/items.",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Only include category assignments with confidence at least this value.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=None,
        help="Only include documents with overall score at least this value.",
    )
    parser.add_argument(
        "--primary-only",
        action="store_true",
        help="Only include primary category assignments. Enabled by default for top-items.",
    )
    parser.add_argument(
        "--exclude-weak",
        action="store_true",
        default=True,
        help="Exclude weak/noisy documents. Enabled by default.",
    )
    parser.add_argument(
        "--include-weak",
        action="store_true",
        help="Include documents marked weak/noisy.",
    )


def _add_pipeline_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path. Default: {DEFAULT_DB_PATH}",
    )
    parser.add_argument(
        "--input-path",
        type=Path,
        default=None,
        help="Specific WhatsApp JSONL export to ingest. Defaults to latest JSONL in --input-dir.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=DEFAULT_INPUT_PATH.parent,
        help=f"Directory for latest WhatsApp export lookup. Default: {DEFAULT_INPUT_PATH.parent}",
    )
    _add_pipeline_runtime_args(parser)


def _add_pipeline_runtime_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Raw HTML cache directory. Default: {DEFAULT_CACHE_DIR}",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of links to fetch.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Seconds to wait for each request. Default: 30",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Fetch retry attempts per request. Default: 3",
    )
    parser.add_argument(
        "--retry-delay",
        type=int,
        default=1,
        help="Seconds between fetch retries. Default: 1",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug pipeline logging.",
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


def _handle_init_db(args: argparse.Namespace) -> int:
    init_db(args.db_path)
    print(f"Initialized database: {args.db_path}")
    return 0


def _handle_import_links(args: argparse.Namespace) -> int:
    summary = import_links(input_path=args.input_path, db_path=args.db_path)
    print(f"Input: {summary.input_path}")
    print(f"Database: {summary.db_path}")
    print(f"Rows read: {summary.rows_read}")
    print(f"Inserted: {summary.inserted}")
    print(f"Duplicates: {summary.duplicates}")
    print(f"Invalid: {summary.invalid}")
    return 0


def _handle_fetch(args: argparse.Namespace) -> int:
    summary = fetch_non_x_links(
        db_path=args.db_path,
        cache_dir=args.cache_dir,
        limit=args.limit,
        platform=args.platform,
        retry_failed=args.retry_failed,
        refresh=args.refresh,
        timeout=args.timeout,
        retries=args.retries,
        retry_delay=args.retry_delay,
        strict_new_only=args.strict_new_only,
    )
    print(f"Database: {summary.db_path}")
    print(f"Cache: {summary.cache_dir}")
    print(f"Selected: {summary.selected}")
    print(f"Succeeded: {summary.succeeded}")
    print(f"Failed: {summary.failed}")
    for result in summary.results:
        if result.status == "success":
            print(f"success link_id={result.link_id} {result.url}")
        else:
            print(f"failed link_id={result.link_id} {result.url} error={result.error}")
    return 0


def _handle_inspect_fetches(args: argparse.Namespace) -> int:
    rows = inspect_fetches(db_path=args.db_path, limit=args.limit, platform=args.platform)
    print(format_fetch_rows(rows))
    return 0


def _handle_run_daily_update(args: argparse.Namespace) -> int:
    configure_logging(verbose=args.verbose)
    result = run_daily_update(
        db_path=args.db_path,
        input_path=args.input_path,
        input_dir=args.input_dir,
        cache_dir=args.cache_dir,
        limit=args.limit,
        timeout=args.timeout,
        retries=args.retries,
        retry_delay=args.retry_delay,
    )
    print(format_pipeline_result(result))
    return 0


def _handle_run_full_rebuild(args: argparse.Namespace) -> int:
    configure_logging(verbose=args.verbose)
    result = run_full_rebuild(
        db_path=args.db_path,
        input_path=args.input_path,
        input_dir=args.input_dir,
        cache_dir=args.cache_dir,
        limit=args.limit,
        platform=args.platform,
        timeout=args.timeout,
        retries=args.retries,
        retry_delay=args.retry_delay,
    )
    print(format_pipeline_result(result))
    return 0


def _handle_refresh_category(args: argparse.Namespace) -> int:
    configure_logging(verbose=args.verbose)
    result = refresh_category(db_path=args.db_path, category=args.category)
    print(format_pipeline_result(result))
    return 0


def _handle_refresh_platform(args: argparse.Namespace) -> int:
    configure_logging(verbose=args.verbose)
    result = refresh_platform(
        db_path=args.db_path,
        cache_dir=args.cache_dir,
        platform=args.platform,
        limit=args.limit,
        timeout=args.timeout,
        retries=args.retries,
        retry_delay=args.retry_delay,
    )
    print(format_pipeline_result(result))
    return 0


def _handle_summary(args: argparse.Namespace) -> int:
    print(format_summary(get_summary(args.db_path)))
    return 0


def _handle_export_jsonl(args: argparse.Namespace) -> int:
    result = export_jsonl(db_path=args.db_path, output_path=args.output_path)
    print(f"Exported records: {result.records_exported}")
    print(f"Output: {result.output_path}")
    return 0


def _handle_export_markdown(args: argparse.Namespace) -> int:
    result = export_markdown(db_path=args.db_path, output_path=args.output_path)
    print(f"Exported records: {result.records_exported}")
    print(f"Output: {result.output_path}")
    return 0


def _handle_export_github(args: argparse.Namespace) -> int:
    result = export_github_jsonl(db_path=args.db_path, output_path=args.output_path)
    print(f"Exported GitHub records: {result.records_exported}")
    print(f"Output: {result.output_path}")
    return 0


def _handle_extract_workflows(args: argparse.Namespace) -> int:
    result = extract_workflows(
        db_path=args.db_path,
        input_jsonl=args.input_jsonl,
        output_path=args.output_path,
        limit=args.limit,
        platform=args.platform,
    )
    print(f"Records read: {result.records_read}")
    print(f"Workflows exported: {result.workflows_exported}")
    print(f"Output: {result.output_path}")
    return 0


def _handle_extract_top_workflows(args: argparse.Namespace) -> int:
    result = extract_top_workflows(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
        min_score=args.min_score,
        primary_only=not args.include_secondary,
        exclude_weak=args.exclude_weak and not args.include_weak,
        refresh=args.refresh,
    )
    print(f"Documents selected: {result.documents_selected}")
    print(f"Workflows created: {result.workflows_created}")
    print(f"Workflows total: {result.workflows_total}")
    return 0


def _handle_inspect_workflows(args: argparse.Namespace) -> int:
    rows = inspect_workflows(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
    )
    print(format_workflows(rows))
    return 0


def _handle_list_noisy_github(args: argparse.Namespace) -> int:
    rows = list_noisy_github_rows(db_path=args.db_path, limit=args.limit)
    print(format_github_quality_rows(rows))
    return 0


def _handle_list_clean_github(args: argparse.Namespace) -> int:
    rows = list_clean_github_rows(db_path=args.db_path, limit=args.limit)
    print(format_github_quality_rows(rows))
    return 0


def _handle_github_quality_summary(args: argparse.Namespace) -> int:
    print(format_github_quality_summary(github_quality_summary(args.db_path)))
    return 0


def _handle_backfill_documents(args: argparse.Namespace) -> int:
    result = backfill_documents(args.db_path)
    print(f"Documents added: {result.documents}")
    print(f"Relations added: {result.relations}")
    print(f"Metadata rows added: {result.metadata}")
    return 0


def _handle_semantic_summary(args: argparse.Namespace) -> int:
    print(format_semantic_summary(get_semantic_summary(args.db_path)))
    return 0


def _handle_inspect_documents(args: argparse.Namespace) -> int:
    rows = inspect_documents(
        db_path=args.db_path,
        limit=args.limit,
        platform=args.platform,
        doc_type=args.doc_type,
    )
    print(format_documents(rows))
    return 0


def _handle_inspect_document_relations(args: argparse.Namespace) -> int:
    rows = inspect_document_relations(db_path=args.db_path, limit=args.limit)
    print(format_document_relations(rows))
    return 0


def _handle_enrich_links(args: argparse.Namespace) -> int:
    result = enrich_links(
        db_path=args.db_path,
        cache_dir=args.cache_dir,
        timeout=args.timeout,
        retries=args.retries,
        retry_delay=args.retry_delay,
        max_iterations=args.max_iterations,
    )
    print(f"New links inserted: {result.new_links}")
    print(f"Links fetched: {result.fetched_links}")
    print(f"New documents: {result.new_documents}")
    print(f"New relations: {result.new_relations}")
    print("")
    print("Sample relations:")
    print(format_document_relations(sample_enriched_relations(args.db_path, args.sample_limit)))
    return 0


def _handle_seed_categories(args: argparse.Namespace) -> int:
    result = seed_categories(args.db_path)
    print(f"Categories inserted: {result.inserted}")
    print(f"Categories total: {result.total}")
    return 0


def _handle_classify_documents(args: argparse.Namespace) -> int:
    result = classify_documents(args.db_path)
    print(f"Documents classified: {result.documents_classified}")
    print(f"Assignments added: {result.assignments_added}")
    print(f"Assignments total: {result.assignments_total}")
    return 0


def _handle_show_category_summary(args: argparse.Namespace) -> int:
    counts, samples = category_summary(
        db_path=args.db_path,
        exclude_weak=not args.include_weak,
        primary_only=args.primary_only,
        min_confidence=args.min_confidence,
    )
    print(format_category_summary(counts, samples))
    return 0


def _handle_seed_tags(args: argparse.Namespace) -> int:
    result = seed_tags(args.db_path)
    print(f"Tags inserted: {result.inserted}")
    print(f"Tags total: {result.total}")
    return 0


def _handle_tag_documents(args: argparse.Namespace) -> int:
    result = tag_documents(args.db_path)
    print(f"Documents tagged: {result.documents_tagged}")
    print(f"Tag assignments added: {result.assignments_added}")
    print(f"Tag assignments total: {result.assignments_total}")
    return 0


def _handle_show_tag_summary(args: argparse.Namespace) -> int:
    counts, samples = tag_summary(
        db_path=args.db_path,
        exclude_weak=args.exclude_weak and not args.include_weak,
        min_confidence=args.min_confidence,
    )
    print(format_tag_summary(counts, samples))
    return 0


def _handle_inspect_tags(args: argparse.Namespace) -> int:
    rows = inspect_tags(
        db_path=args.db_path,
        tag=args.tag,
        limit=args.limit,
        exclude_weak=args.exclude_weak,
        min_confidence=args.min_confidence,
        primary_category=args.primary_category,
    )
    print(format_tag_inspection(rows))
    return 0


def _handle_score_documents(args: argparse.Namespace) -> int:
    result = score_documents(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
        min_confidence=args.min_confidence,
        primary_only=args.primary_only,
        clean_only=args.exclude_weak and not args.include_weak,
    )
    print(f"Documents scored: {result.documents_scored}")
    print(f"Scores added: {result.scores_added}")
    print(f"Scores total: {result.scores_total}")
    return 0


def _handle_inspect_scores(args: argparse.Namespace) -> int:
    rows = inspect_scores(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit or 20,
        min_confidence=args.min_confidence,
        min_score=args.min_score,
        primary_only=args.primary_only,
        clean_only=args.exclude_weak and not args.include_weak,
    )
    print(format_scores(rows))
    return 0


def _handle_top_items(args: argparse.Namespace) -> int:
    if not args.category:
        raise SystemExit("top-items requires --category <name>")
    rows = top_items(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit or 3,
        min_confidence=args.min_confidence,
        min_score=args.min_score if args.min_score is not None else 0.5,
        primary_only=True,
        clean_only=args.exclude_weak and not args.include_weak,
    )
    print(format_top_items(rows))
    return 0


def _handle_inspect_candidate_groups(args: argparse.Namespace) -> int:
    rows = inspect_candidate_groups(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
        primary_only=args.primary_only and not args.include_secondary,
    )
    print(format_candidate_groups(rows))
    return 0


def _handle_ranking_gaps(args: argparse.Namespace) -> int:
    gaps = ranking_gaps(db_path=args.db_path, limit=args.limit)
    print(format_ranking_gaps(gaps))
    return 0


def _handle_inspect_promotion_candidates(args: argparse.Namespace) -> int:
    candidates = inspect_promotion_candidates(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
    )
    print(format_promotion_candidates(candidates))
    return 0


def _handle_promote_ranking_candidates(args: argparse.Namespace) -> int:
    result = promote_ranking_candidates(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
    )
    print(format_promotion_result(result))
    return 0


def _handle_inspect_unscored_candidates(args: argparse.Namespace) -> int:
    groups = inspect_unscored_candidates(
        db_path=args.db_path,
        category=args.category,
        limit=args.limit,
    )
    print(format_unscored_candidates(groups))
    return 0


def _handle_inspect_categories(args: argparse.Namespace) -> int:
    rows = inspect_categories(
        db_path=args.db_path,
        category=args.category,
        platform=args.platform,
        doc_type=args.doc_type,
        limit=args.limit,
        clean_only=args.clean_only,
        primary_only=args.primary_only,
        min_confidence=args.min_confidence,
        exclude_weak=args.exclude_weak,
    )
    print(format_category_inspection(rows))
    return 0


def _handle_inspect_uncertain_categories(args: argparse.Namespace) -> int:
    rows = inspect_uncertain_categories(db_path=args.db_path, limit=args.limit)
    print(format_category_inspection(rows))
    return 0


def _handle_inspect_document_quality(args: argparse.Namespace) -> int:
    rows = inspect_document_quality(
        db_path=args.db_path,
        limit=args.limit,
        only_noisy=args.only_noisy,
        clean_only=args.clean_only,
    )
    print(format_document_quality(rows))
    return 0


def _handle_mark_noisy_documents(args: argparse.Namespace) -> int:
    result = mark_noisy_documents(args.db_path)
    print(f"Documents reviewed: {result.reviewed}")
    print(f"Documents marked weak: {result.marked_weak}")
    return 0


def _handle_inspect_duplicate_documents(args: argparse.Namespace) -> int:
    rows = inspect_duplicate_documents(db_path=args.db_path, limit=args.limit)
    print(format_duplicate_documents(rows))
    return 0


def _handle_mark_duplicate_documents(args: argparse.Namespace) -> int:
    result = mark_duplicate_documents(args.db_path)
    print(f"Duplicate groups found: {result.duplicate_groups}")
    print(f"Documents marked duplicate: {result.documents_marked}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
