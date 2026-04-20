"""GitHub extraction quality inspection helpers."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from textwrap import shorten

from .db import connect, init_db
from .github_fetcher import GITHUB_NOISE_TERMS

PREVIEW_WIDTH = 180


@dataclass(frozen=True)
class GitHubQualityRow:
    link_id: int
    original_url: str
    repo_owner: str | None
    repo_name: str | None
    raw_length: int
    clean_length: int
    noise_terms: list[str]
    raw_noise_terms: list[str]
    clean_preview: str


@dataclass(frozen=True)
class GitHubQualitySummary:
    total_github: int
    fetched_github: int
    clean_text_present: int
    noisy_raw_rows: int
    noisy_clean_rows: int
    average_raw_length: float
    average_clean_length: float


def list_noisy_github_rows(
    db_path: Path | str,
    limit: int = 20,
) -> list[GitHubQualityRow]:
    rows = _github_rows(db_path)
    noisy = [
        row
        for row in rows
        if row.noise_terms or row.clean_length == 0 or row.clean_length < 80
    ]
    return noisy[:limit]


def list_clean_github_rows(
    db_path: Path | str,
    limit: int = 20,
) -> list[GitHubQualityRow]:
    rows = _github_rows(db_path)
    clean = [
        row
        for row in rows
        if row.clean_length >= 80 and not _noise_terms(row.clean_preview)
    ]
    return clean[:limit]


def github_quality_summary(db_path: Path | str) -> GitHubQualitySummary:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        total_github = conn.execute(
            "SELECT COUNT(*) AS count FROM links WHERE platform = 'github'"
        ).fetchone()["count"]
    rows = _github_rows(db_path)
    raw_lengths = [row.raw_length for row in rows]
    clean_lengths = [row.clean_length for row in rows]
    return GitHubQualitySummary(
        total_github=int(total_github),
        fetched_github=len(rows),
        clean_text_present=sum(1 for row in rows if row.clean_length > 0),
        noisy_raw_rows=sum(1 for row in rows if row.raw_noise_terms),
        noisy_clean_rows=sum(1 for row in rows if row.noise_terms),
        average_raw_length=_average(raw_lengths),
        average_clean_length=_average(clean_lengths),
    )


def format_github_quality_rows(rows: list[GitHubQualityRow]) -> str:
    if not rows:
        return "No GitHub rows found."
    blocks = []
    for row in rows:
        repo = f"{row.repo_owner}/{row.repo_name}" if row.repo_owner and row.repo_name else "-"
        blocks.append(
            "\n".join(
                [
                    f"link_id: {row.link_id}",
                    f"  original_url: {row.original_url}",
                    f"  repo: {repo}",
                    f"  raw_length: {row.raw_length}",
                    f"  clean_length: {row.clean_length}",
                    f"  clean_noise_terms: {', '.join(row.noise_terms) if row.noise_terms else '-'}",
                    f"  raw_noise_terms: {', '.join(row.raw_noise_terms) if row.raw_noise_terms else '-'}",
                    f"  clean_preview: {row.clean_preview or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_github_quality_summary(summary: GitHubQualitySummary) -> str:
    return "\n".join(
        [
            f"total github links: {summary.total_github}",
            f"fetched github links: {summary.fetched_github}",
            f"clean text present: {summary.clean_text_present}",
            f"noisy raw rows: {summary.noisy_raw_rows}",
            f"noisy clean rows: {summary.noisy_clean_rows}",
            f"average raw length: {summary.average_raw_length:.1f}",
            f"average clean length: {summary.average_clean_length:.1f}",
        ]
    )


def _github_rows(db_path: Path | str) -> list[GitHubQualityRow]:
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT
                links.id AS link_id,
                links.raw_url AS original_url,
                fetch.repo_owner AS repo_owner,
                fetch.repo_name AS repo_name,
                fetch.main_text AS main_text,
                fetch.clean_main_text AS clean_main_text
            FROM links
            JOIN link_fetches AS fetch ON fetch.link_id = links.id
            WHERE links.platform = 'github'
            ORDER BY links.id
            """
        ).fetchall()

    results = []
    for row in rows:
        raw_text = row["main_text"] or ""
        clean_text = row["clean_main_text"] or ""
        raw_noise_terms = _noise_terms(raw_text)
        clean_noise_terms = _noise_terms(clean_text)
        results.append(
            GitHubQualityRow(
                link_id=int(row["link_id"]),
                original_url=str(row["original_url"]),
                repo_owner=row["repo_owner"],
                repo_name=row["repo_name"],
                raw_length=len(raw_text),
                clean_length=len(clean_text),
                noise_terms=clean_noise_terms,
                raw_noise_terms=raw_noise_terms,
                clean_preview=shorten(
                    " ".join(clean_text.split()),
                    width=PREVIEW_WIDTH,
                    placeholder="...",
                ),
            )
        )
    return results


def _noise_terms(value: str) -> list[str]:
    lines = [" ".join(line.casefold().split()) for line in value.splitlines()]
    found = []
    for term in GITHUB_NOISE_TERMS:
        if " " in term:
            if any(term in line for line in lines):
                found.append(term)
            continue
        if any(line == term or _is_metric_line(line, term) for line in lines):
            found.append(term)
    return found


def _is_metric_line(line: str, term: str) -> bool:
    if not line.startswith(f"{term} "):
        return False
    rest = line[len(term) + 1 :]
    return bool(rest) and (rest[0].isdigit() or rest[0] in {"-", "—"})


def _average(values: list[int]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)
