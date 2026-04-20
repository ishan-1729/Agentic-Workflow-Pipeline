"""Pipeline summary inspection."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db import connect, init_db


@dataclass(frozen=True)
class PipelineSummary:
    total_links: int
    total_fetched: int
    total_success: int
    total_failed: int
    counts_by_platform: dict[str, int]


def get_summary(db_path: Path | str) -> PipelineSummary:
    """Return aggregate ingestion/fetch counts."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(links.id) AS total_links,
                COUNT(fetch.link_id) AS total_fetched,
                COALESCE(SUM(fetch.fetch_status = 'success'), 0) AS total_success,
                COALESCE(SUM(fetch.fetch_status = 'failed'), 0) AS total_failed
            FROM links
            LEFT JOIN link_fetches AS fetch ON fetch.link_id = links.id
            """
        ).fetchone()
        platform_rows = conn.execute(
            """
            SELECT platform, COUNT(*) AS count
            FROM links
            GROUP BY platform
            ORDER BY platform
            """
        ).fetchall()

    return PipelineSummary(
        total_links=int(totals["total_links"]),
        total_fetched=int(totals["total_fetched"]),
        total_success=int(totals["total_success"]),
        total_failed=int(totals["total_failed"]),
        counts_by_platform={
            str(row["platform"]): int(row["count"]) for row in platform_rows
        },
    )


def format_summary(summary: PipelineSummary) -> str:
    """Format summary counts for terminal output."""
    lines = [
        f"total links: {summary.total_links}",
        f"total fetched: {summary.total_fetched}",
        f"total success: {summary.total_success}",
        f"total failed: {summary.total_failed}",
        "",
        "counts by platform:",
    ]
    if not summary.counts_by_platform:
        lines.append("  - none")
    else:
        for platform, count in summary.counts_by_platform.items():
            lines.append(f"  - {platform}: {count}")
    return "\n".join(lines)
