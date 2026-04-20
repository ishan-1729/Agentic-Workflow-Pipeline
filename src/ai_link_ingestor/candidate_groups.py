"""Candidate grouping and ranking readiness inspection."""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .db import connect, init_db
from .document_quality import detect_noise
from .scoring import score_document_ids
from .url_utils import normalize_url

LOW_CONFIDENCE_THRESHOLD = 0.70
TWEET_DOMINATED_THRESHOLD = 0.60
UNSCORED_THRESHOLD = 0.50
STRONG_SECONDARY_CONFIDENCE = 0.70
STRONG_SECONDARY_SCORE = 0.50

WRAPPER_NOISE_NOTES = {
    "browser JavaScript disabled page",
    "generic X missing-page chrome",
}


@dataclass(frozen=True)
class CandidateGroup:
    document_ids: tuple[int, ...]
    canonical_url: str
    category: str
    primary_categories: tuple[str, ...]
    score_coverage: str
    top_score: float | None
    unscored_document_ids: tuple[int, ...]
    notes: tuple[str, ...]
    label: str


@dataclass(frozen=True)
class RankingGap:
    category: str
    primary_documents: int
    candidate_groups: int
    average_confidence: float | None
    tweet_only_groups: int
    unscored_documents: int
    duplicate_or_wrapper_groups: int
    strong_secondary_document_ids: tuple[int, ...]
    top_unscored_document_ids: tuple[int, ...]
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class PromotionCandidate:
    category: str
    document_ids: tuple[int, ...]
    canonical_url: str
    current_primary_document_ids: tuple[int, ...]
    promotable_secondary_document_ids: tuple[int, ...]
    reason: str
    score_coverage: str
    top_score: float | None
    label: str


@dataclass(frozen=True)
class PromotionResult:
    candidates_found: int
    documents_scored: int
    scores_added: int
    scores_total: int
    candidate_document_ids: tuple[int, ...]


@dataclass(frozen=True)
class UnscoredCandidateGroup:
    document_ids: tuple[int, ...]
    canonical_url: str
    category: str
    score_coverage: str
    top_score: float | None
    unscored_document_ids: tuple[int, ...]
    unscored_durable_document_ids: tuple[int, ...]
    notes: tuple[str, ...]
    label: str


class _UnionFind:
    def __init__(self, ids: list[int]) -> None:
        self._parents = {document_id: document_id for document_id in ids}

    def find(self, document_id: int) -> int:
        parent = self._parents[document_id]
        if parent != document_id:
            self._parents[document_id] = self.find(parent)
        return self._parents[document_id]

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        keep, move = sorted((left_root, right_root))
        self._parents[move] = keep


def inspect_candidate_groups(
    db_path: Path | str,
    category: str | None = None,
    limit: int = 20,
    primary_only: bool = True,
) -> list[CandidateGroup]:
    """Return canonical candidate groups for category review."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = _document_rows(conn)
        if not rows:
            return []
        groups = _build_groups(conn, rows)
        candidates = [
            _candidate_group(rows, ids, category)
            for ids in groups
            if _group_matches_category(rows, ids, category, primary_only)
        ]
    candidates.sort(key=_candidate_sort_key)
    return candidates[:limit]


def ranking_gaps(db_path: Path | str, limit: int = 20) -> list[RankingGap]:
    """Return category-level ranking readiness gaps."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = _document_rows(conn)
        if not rows:
            return []
        groups = _build_groups(conn, rows)
        categories = [
            row["name"]
            for row in conn.execute("SELECT name FROM categories ORDER BY name").fetchall()
        ]

    gaps: list[RankingGap] = []
    for category in categories:
        primary_rows = [
            row
            for row in rows.values()
            if row["primary_category"] == category
        ]
        if not primary_rows:
            continue

        matched_groups = [
            ids
            for ids in groups
            if _group_matches_category(rows, ids, category, primary_only=True)
        ]
        tweet_only_groups = sum(
            1 for ids in matched_groups if _is_tweet_only_group(rows, ids)
        )
        duplicate_or_wrapper_groups = sum(
            1 for ids in matched_groups if _has_duplicate_or_wrapper_notes(rows, ids)
        )
        unscored_rows = [row for row in primary_rows if row["overall_score"] is None]
        strong_secondary_ids = _strong_secondary_document_ids(rows, category)
        top_unscored_ids = tuple(
            int(row["document_id"])
            for row in sorted(
                unscored_rows,
                key=lambda row: (
                    -float(row["primary_confidence"] or 0.0),
                    _is_wrapper(row),
                    int(row["document_id"]),
                ),
            )[:5]
        )
        avg_confidence = sum(
            float(row["primary_confidence"] or 0.0) for row in primary_rows
        ) / len(primary_rows)
        reasons = _gap_reasons(
            average_confidence=avg_confidence,
            tweet_only_groups=tweet_only_groups,
            group_count=len(matched_groups),
            unscored_count=len(unscored_rows),
            primary_count=len(primary_rows),
            duplicate_or_wrapper_groups=duplicate_or_wrapper_groups,
            strong_secondary_ids=strong_secondary_ids,
        )
        if not reasons:
            continue
        gaps.append(
            RankingGap(
                category=category,
                primary_documents=len(primary_rows),
                candidate_groups=len(matched_groups),
                average_confidence=avg_confidence,
                tweet_only_groups=tweet_only_groups,
                unscored_documents=len(unscored_rows),
                duplicate_or_wrapper_groups=duplicate_or_wrapper_groups,
                strong_secondary_document_ids=strong_secondary_ids,
                top_unscored_document_ids=top_unscored_ids,
                reasons=tuple(reasons),
            )
        )

    gaps.sort(
        key=lambda gap: (
            0 if gap.average_confidence is not None
            and gap.average_confidence < LOW_CONFIDENCE_THRESHOLD
            else 1,
            -len(gap.reasons),
            -(gap.unscored_documents / max(gap.primary_documents, 1)),
            gap.category,
        )
    )
    return gaps[:limit]


def inspect_promotion_candidates(
    db_path: Path | str,
    category: str | None = None,
    limit: int = 20,
) -> list[PromotionCandidate]:
    """Return proposed secondary artifacts for ranking promotion review."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = _document_rows(conn)
        if not rows:
            return []
        groups = _build_groups(conn, rows)
        categories = _selected_categories(conn, category)

    candidates: list[PromotionCandidate] = []
    for category_name in categories:
        tweet_dominated = _category_is_tweet_dominated(rows, groups, category_name)
        for ids in groups:
            candidate = _promotion_candidate(
                rows,
                ids,
                category=category_name,
                tweet_dominated=tweet_dominated,
            )
            if candidate is not None:
                candidates.append(candidate)

    candidates.sort(key=_promotion_sort_key)
    return candidates[:limit]


def promote_ranking_candidates(
    db_path: Path | str,
    category: str | None = None,
    limit: int = 50,
) -> PromotionResult:
    """Score promotable secondary artifacts without changing category assignments."""
    candidates = inspect_promotion_candidates(
        db_path=db_path,
        category=category,
        limit=limit,
    )
    document_ids = tuple(
        sorted(
            {
                document_id
                for candidate in candidates
                for document_id in candidate.promotable_secondary_document_ids
            }
        )
    )
    result = score_document_ids(db_path, document_ids)
    return PromotionResult(
        candidates_found=len(candidates),
        documents_scored=result.documents_scored,
        scores_added=result.scores_added,
        scores_total=result.scores_total,
        candidate_document_ids=document_ids,
    )


def inspect_unscored_candidates(
    db_path: Path | str,
    category: str | None = None,
    limit: int = 20,
) -> list[UnscoredCandidateGroup]:
    """Return candidate groups with missing score coverage."""
    init_db(db_path)
    with closing(connect(db_path)) as conn:
        rows = _document_rows(conn)
        if not rows:
            return []
        groups = _build_groups(conn, rows)

    unscored_groups = [
        _unscored_candidate_group(rows, ids, category)
        for ids in groups
        if _group_matches_category(rows, ids, category, primary_only=True)
        and any(rows[document_id]["overall_score"] is None for document_id in ids)
    ]
    unscored_groups.sort(key=_unscored_sort_key)
    return unscored_groups[:limit]


def format_candidate_groups(groups: list[CandidateGroup]) -> str:
    """Format candidate groups for terminal output."""
    if not groups:
        return "No candidate groups found."
    blocks = []
    for index, group in enumerate(groups, start=1):
        top_score = "-" if group.top_score is None else f"{group.top_score:.2f}"
        unscored = _format_ids(group.unscored_document_ids)
        notes = "; ".join(group.notes) if group.notes else "-"
        blocks.append(
            "\n".join(
                [
                    f"{index}. grouped_document_ids: {_format_ids(group.document_ids)}",
                    f"   canonical_url: {group.canonical_url or '-'}",
                    f"   category: {group.category}",
                    f"   primary_categories: {', '.join(group.primary_categories) or '-'}",
                    f"   score_coverage: {group.score_coverage}",
                    f"   top_score: {top_score}",
                    f"   unscored_document_ids: {unscored}",
                    f"   duplicate_wrapper_notes: {notes}",
                    f"   label: {group.label or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_ranking_gaps(gaps: list[RankingGap]) -> str:
    """Format ranking readiness gaps for terminal output."""
    if not gaps:
        return "No ranking readiness gaps found."
    blocks = []
    for gap in gaps:
        average_confidence = (
            "-" if gap.average_confidence is None else f"{gap.average_confidence:.2f}"
        )
        blocks.append(
            "\n".join(
                [
                    f"category: {gap.category}",
                    f"  reasons: {', '.join(gap.reasons)}",
                    f"  primary_documents: {gap.primary_documents}",
                    f"  candidate_groups: {gap.candidate_groups}",
                    f"  average_confidence: {average_confidence}",
                    f"  tweet_only_groups: {gap.tweet_only_groups}",
                    f"  unscored_documents: {gap.unscored_documents}",
                    f"  duplicate_or_wrapper_groups: {gap.duplicate_or_wrapper_groups}",
                    f"  top_unscored_document_ids: {_format_ids(gap.top_unscored_document_ids)}",
                    f"  strong_secondary_document_ids: {_format_ids(gap.strong_secondary_document_ids)}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_promotion_candidates(candidates: list[PromotionCandidate]) -> str:
    """Format promotion candidates for terminal output."""
    if not candidates:
        return "No promotion candidates found."
    blocks = []
    for candidate in candidates:
        top_score = "-" if candidate.top_score is None else f"{candidate.top_score:.2f}"
        blocks.append(
            "\n".join(
                [
                    f"category: {candidate.category}",
                    f"  candidate_group: {_format_ids(candidate.document_ids)}",
                    f"  canonical_url: {candidate.canonical_url or '-'}",
                    f"  current_primary_docs: {_format_ids(candidate.current_primary_document_ids)}",
                    f"  promotable_secondary_docs: {_format_ids(candidate.promotable_secondary_document_ids)}",
                    f"  score_coverage: {candidate.score_coverage}",
                    f"  top_score: {top_score}",
                    f"  reason: {candidate.reason}",
                    f"  label: {candidate.label or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def format_promotion_result(result: PromotionResult) -> str:
    """Format idempotent promotion-readiness scoring results."""
    return "\n".join(
        [
            f"Promotion candidates found: {result.candidates_found}",
            f"Promotable documents considered: {_format_ids(result.candidate_document_ids)}",
            f"Documents scored: {result.documents_scored}",
            f"Scores added: {result.scores_added}",
            f"Scores total: {result.scores_total}",
            "Category assignments changed: 0",
        ]
    )


def format_unscored_candidates(groups: list[UnscoredCandidateGroup]) -> str:
    """Format unscored candidate groups for terminal output."""
    if not groups:
        return "No unscored candidate groups found."
    blocks = []
    for group in groups:
        top_score = "-" if group.top_score is None else f"{group.top_score:.2f}"
        notes = "; ".join(group.notes) if group.notes else "-"
        blocks.append(
            "\n".join(
                [
                    f"grouped_document_ids: {_format_ids(group.document_ids)}",
                    f"  canonical_url: {group.canonical_url or '-'}",
                    f"  category: {group.category}",
                    f"  score_coverage: {group.score_coverage}",
                    f"  top_score: {top_score}",
                    f"  unscored_document_ids: {_format_ids(group.unscored_document_ids)}",
                    f"  unscored_durable_document_ids: {_format_ids(group.unscored_durable_document_ids)}",
                    f"  notes: {notes}",
                    f"  label: {group.label or '-'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def _document_rows(conn: sqlite3.Connection) -> dict[int, sqlite3.Row]:
    rows = conn.execute(
        """
        WITH secondary AS (
            SELECT
                document_categories.document_id,
                group_concat(categories.name || ':' || printf('%.2f', document_categories.confidence), ', ') AS secondary_categories,
                group_concat(categories.name, ',') AS secondary_category_names
            FROM document_categories
            JOIN categories ON categories.id = document_categories.category_id
            WHERE document_categories.is_primary = 0
            GROUP BY document_categories.document_id
        )
        SELECT
            documents.id AS document_id,
            documents.parent_document_id,
            documents.doc_type,
            documents.platform,
            documents.url,
            documents.canonical_url,
            documents.title,
            documents.text_content,
            documents.quality_status,
            primary_cat.name AS primary_category,
            primary_dc.confidence AS primary_confidence,
            COALESCE(secondary.secondary_categories, '') AS secondary_categories,
            COALESCE(secondary.secondary_category_names, '') AS secondary_category_names,
            scores.overall_score
        FROM documents
        LEFT JOIN document_categories AS primary_dc
            ON primary_dc.document_id = documents.id
           AND primary_dc.is_primary = 1
        LEFT JOIN categories AS primary_cat
            ON primary_cat.id = primary_dc.category_id
        LEFT JOIN secondary
            ON secondary.document_id = documents.id
        LEFT JOIN document_scores AS scores
            ON scores.document_id = documents.id
        ORDER BY documents.id
        """
    ).fetchall()
    return {int(row["document_id"]): row for row in rows}


def _build_groups(conn: sqlite3.Connection, rows: dict[int, sqlite3.Row]) -> list[tuple[int, ...]]:
    union_find = _UnionFind(list(rows))

    by_url: dict[str, list[int]] = defaultdict(list)
    for document_id, row in rows.items():
        url_key = _candidate_url_key(row["canonical_url"] or row["url"] or "")
        if url_key:
            by_url[url_key].append(document_id)
        parent_id = row["parent_document_id"]
        if parent_id is not None and int(parent_id) in rows:
            union_find.union(document_id, int(parent_id))

    for ids in by_url.values():
        first_id = ids[0]
        for document_id in ids[1:]:
            union_find.union(first_id, document_id)

    relation_rows = conn.execute(
        """
        SELECT from_document_id, to_document_id
        FROM document_relations
        WHERE relation_type = 'links_to'
        """
    ).fetchall()
    non_x_link_counts: Counter[int] = Counter()
    for row in relation_rows:
        left = int(row["from_document_id"])
        right = int(row["to_document_id"])
        if left not in rows or right not in rows:
            continue
        if _is_x_to_non_x(rows[left], rows[right]):
            non_x_link_counts[left] += 1
        elif _is_x_to_non_x(rows[right], rows[left]):
            non_x_link_counts[right] += 1

    for row in relation_rows:
        left = int(row["from_document_id"])
        right = int(row["to_document_id"])
        if left not in rows or right not in rows:
            continue
        if _is_x_to_non_x(rows[left], rows[right]) and non_x_link_counts[left] == 1:
            union_find.union(left, right)
        elif _is_x_to_non_x(rows[right], rows[left]) and non_x_link_counts[right] == 1:
            union_find.union(left, right)

    grouped: dict[int, list[int]] = defaultdict(list)
    for document_id in rows:
        grouped[union_find.find(document_id)].append(document_id)
    return [tuple(sorted(ids)) for ids in grouped.values()]


def _group_matches_category(
    rows: dict[int, sqlite3.Row],
    ids: tuple[int, ...],
    category: str | None,
    primary_only: bool,
) -> bool:
    if category is None:
        return True
    for document_id in ids:
        row = rows[document_id]
        if row["primary_category"] == category:
            return True
        if not primary_only and category in _secondary_category_names(row):
            return True
    return False


def _candidate_group(
    rows: dict[int, sqlite3.Row],
    ids: tuple[int, ...],
    category: str | None,
) -> CandidateGroup:
    group_rows = [rows[document_id] for document_id in ids]
    scored_rows = [row for row in group_rows if row["overall_score"] is not None]
    unscored_ids = tuple(
        int(row["document_id"]) for row in group_rows if row["overall_score"] is None
    )
    primary_categories = tuple(
        f"{category_name}({count})"
        for category_name, count in sorted(
            Counter(
                row["primary_category"] or "-"
                for row in group_rows
            ).items()
        )
    )
    top_score = (
        max(float(row["overall_score"]) for row in scored_rows)
        if scored_rows
        else None
    )
    return CandidateGroup(
        document_ids=ids,
        canonical_url=_best_canonical_url(group_rows),
        category=category or _dominant_primary_category(group_rows),
        primary_categories=primary_categories,
        score_coverage=f"{len(scored_rows)}/{len(group_rows)}",
        top_score=top_score,
        unscored_document_ids=unscored_ids,
        notes=tuple(_group_notes(group_rows)),
        label=_best_label(group_rows),
    )


def _promotion_candidate(
    rows: dict[int, sqlite3.Row],
    ids: tuple[int, ...],
    category: str,
    tweet_dominated: bool,
) -> PromotionCandidate | None:
    group_rows = [rows[document_id] for document_id in ids]
    primary_rows = [row for row in group_rows if row["primary_category"] == category]
    secondary_rows = [
        row
        for row in group_rows
        if row["primary_category"] != category
        and _is_durable_artifact(row)
    ]
    if not primary_rows:
        secondary_rows = [
            row
            for row in group_rows
            if _secondary_confidence(row, category) is not None
            and _secondary_confidence(row, category) >= STRONG_SECONDARY_CONFIDENCE
            and _is_durable_artifact(row)
        ]
    if not secondary_rows:
        return None

    promotable_rows: list[sqlite3.Row] = []
    reasons: list[str] = []
    group_has_linked_artifact = _group_has_linked_artifact(group_rows)
    primary_is_tweet_or_wrapper = any(_is_tweet_or_wrapper(row) for row in primary_rows)
    best_primary_score = _best_score(primary_rows)

    for row in secondary_rows:
        row_reasons: list[str] = []
        secondary_confidence = _secondary_confidence(row, category)
        if secondary_confidence is not None and secondary_confidence >= STRONG_SECONDARY_CONFIDENCE:
            row_reasons.append("strong secondary assignment")
        if group_has_linked_artifact and primary_rows:
            row_reasons.append("linked durable artifact in candidate group")
        if tweet_dominated:
            row_reasons.append("category is tweet-only dominated")
        if (
            primary_is_tweet_or_wrapper
            and row["overall_score"] is not None
            and float(row["overall_score"]) > best_primary_score
        ):
            row_reasons.append("better scored durable artifact than primary tweet/wrapper")
        if not primary_rows and secondary_confidence is not None:
            row_reasons.append("secondary artifact may deserve promotion into ranking queue")

        if row_reasons:
            promotable_rows.append(row)
            reasons.extend(row_reasons)

    if not promotable_rows:
        return None

    scored_rows = [row for row in group_rows if row["overall_score"] is not None]
    top_score = (
        max(float(row["overall_score"]) for row in scored_rows)
        if scored_rows
        else None
    )
    return PromotionCandidate(
        category=category,
        document_ids=ids,
        canonical_url=_best_canonical_url(group_rows),
        current_primary_document_ids=tuple(
            int(row["document_id"]) for row in primary_rows
        ),
        promotable_secondary_document_ids=tuple(
            int(row["document_id"]) for row in promotable_rows
        ),
        reason="; ".join(_dedupe(reasons)),
        score_coverage=f"{len(scored_rows)}/{len(group_rows)}",
        top_score=top_score,
        label=_best_label(group_rows),
    )


def _unscored_candidate_group(
    rows: dict[int, sqlite3.Row],
    ids: tuple[int, ...],
    category: str | None,
) -> UnscoredCandidateGroup:
    group_rows = [rows[document_id] for document_id in ids]
    scored_rows = [row for row in group_rows if row["overall_score"] is not None]
    unscored_rows = [row for row in group_rows if row["overall_score"] is None]
    durable_unscored_rows = [
        row for row in unscored_rows if _is_durable_artifact(row)
    ]
    top_score = (
        max(float(row["overall_score"]) for row in scored_rows)
        if scored_rows
        else None
    )
    return UnscoredCandidateGroup(
        document_ids=ids,
        canonical_url=_best_canonical_url(group_rows),
        category=category or _dominant_primary_category(group_rows),
        score_coverage=f"{len(scored_rows)}/{len(group_rows)}",
        top_score=top_score,
        unscored_document_ids=tuple(int(row["document_id"]) for row in unscored_rows),
        unscored_durable_document_ids=tuple(
            int(row["document_id"]) for row in durable_unscored_rows
        ),
        notes=tuple(_group_notes(group_rows)),
        label=_best_label(group_rows),
    )


def _group_notes(rows: list[sqlite3.Row]) -> list[str]:
    notes: list[str] = []
    platforms = {row["platform"] for row in rows}
    if "x" in platforms and any(platform != "x" for platform in platforms):
        notes.append("tweet plus linked artifact")
    duplicate_url_ids = _duplicate_url_document_ids(rows)
    if duplicate_url_ids:
        notes.append(f"duplicate canonical URL docs {_format_ids(tuple(duplicate_url_ids))}")
    wrapper_ids = tuple(int(row["document_id"]) for row in rows if _is_wrapper(row))
    if wrapper_ids:
        notes.append(f"wrapper/no-JS docs {_format_ids(wrapper_ids)}")
    if len(wrapper_ids) > 1:
        notes.append("multiple wrapper artifacts need source resolution")
    weak_ids = tuple(
        int(row["document_id"])
        for row in rows
        if row["quality_status"] == "weak"
    )
    if weak_ids:
        notes.append(f"weak docs {_format_ids(weak_ids)}")
    return notes


def _has_duplicate_or_wrapper_notes(
    rows: dict[int, sqlite3.Row],
    ids: tuple[int, ...],
) -> bool:
    group_rows = [rows[document_id] for document_id in ids]
    return bool(_duplicate_url_document_ids(group_rows)) or any(
        _is_wrapper(row) for row in group_rows
    )


def _duplicate_url_document_ids(rows: list[sqlite3.Row]) -> list[int]:
    by_url: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        url_key = _candidate_url_key(row["canonical_url"] or row["url"] or "")
        if url_key:
            by_url[url_key].append(int(row["document_id"]))
    duplicate_ids: list[int] = []
    for ids in by_url.values():
        if len(ids) > 1:
            duplicate_ids.extend(ids)
    return sorted(duplicate_ids)


def _strong_secondary_document_ids(
    rows: dict[int, sqlite3.Row],
    category: str,
) -> tuple[int, ...]:
    strong: list[tuple[float, int]] = []
    for row in rows.values():
        if row["primary_category"] == category:
            continue
        confidence = _secondary_confidence(row, category)
        if confidence is None or confidence < STRONG_SECONDARY_CONFIDENCE:
            continue
        if _is_wrapper(row):
            continue
        score = row["overall_score"]
        substantial_artifact = row["platform"] != "x" or row["doc_type"] not in {
            "tweet",
            "linked_tweet",
        }
        if score is not None and float(score) >= STRONG_SECONDARY_SCORE:
            strong.append((float(score), int(row["document_id"])))
        elif substantial_artifact:
            strong.append((confidence, int(row["document_id"])))
    strong.sort(key=lambda item: (-item[0], item[1]))
    return tuple(document_id for _score, document_id in strong[:5])


def _gap_reasons(
    average_confidence: float,
    tweet_only_groups: int,
    group_count: int,
    unscored_count: int,
    primary_count: int,
    duplicate_or_wrapper_groups: int,
    strong_secondary_ids: tuple[int, ...],
) -> list[str]:
    reasons: list[str] = []
    if average_confidence < LOW_CONFIDENCE_THRESHOLD:
        reasons.append("low average confidence")
    if group_count and tweet_only_groups / group_count >= TWEET_DOMINATED_THRESHOLD:
        reasons.append("tweet-only dominated")
    if primary_count and unscored_count / primary_count >= UNSCORED_THRESHOLD:
        reasons.append("many unscored candidates")
    if duplicate_or_wrapper_groups:
        reasons.append("duplicate or wrapper artifacts")
    if strong_secondary_ids:
        reasons.append("strong secondary promotion candidates")
    return reasons


def _selected_categories(conn: sqlite3.Connection, category: str | None) -> list[str]:
    if category:
        return [category]
    return [
        row["name"]
        for row in conn.execute("SELECT name FROM categories ORDER BY name").fetchall()
    ]


def _category_is_tweet_dominated(
    rows: dict[int, sqlite3.Row],
    groups: list[tuple[int, ...]],
    category: str,
) -> bool:
    matched_groups = [
        ids
        for ids in groups
        if _group_matches_category(rows, ids, category, primary_only=True)
    ]
    if not matched_groups:
        return False
    tweet_only_groups = sum(
        1 for ids in matched_groups if _is_tweet_only_group(rows, ids)
    )
    return tweet_only_groups / len(matched_groups) >= TWEET_DOMINATED_THRESHOLD


def _promotion_sort_key(candidate: PromotionCandidate) -> tuple[str, int, float, int, int]:
    top_score = candidate.top_score if candidate.top_score is not None else -1.0
    all_scored = int(candidate.score_coverage.split("/", 1)[0]) == int(
        candidate.score_coverage.split("/", 1)[1]
    )
    return (
        candidate.category,
        all_scored,
        -top_score,
        -len(candidate.promotable_secondary_document_ids),
        candidate.document_ids[0],
    )


def _unscored_sort_key(group: UnscoredCandidateGroup) -> tuple[int, float, int, int]:
    top_score = group.top_score if group.top_score is not None else -1.0
    return (
        0 if group.unscored_durable_document_ids else 1,
        -top_score,
        -len(group.unscored_document_ids),
        group.document_ids[0],
    )


def _candidate_sort_key(group: CandidateGroup) -> tuple[int, float, int, int]:
    top_score = group.top_score if group.top_score is not None else -1.0
    has_notes = 1 if group.notes else 0
    return (
        -has_notes,
        -top_score,
        -len(group.document_ids),
        group.document_ids[0],
    )


def _is_tweet_only_group(rows: dict[int, sqlite3.Row], ids: tuple[int, ...]) -> bool:
    return all(rows[document_id]["platform"] == "x" for document_id in ids)


def _is_tweet_or_wrapper(row: sqlite3.Row) -> bool:
    return row["platform"] == "x" or _is_wrapper(row)


def _is_durable_artifact(row: sqlite3.Row) -> bool:
    if _is_wrapper(row):
        return False
    if row["quality_status"] == "weak":
        return False
    if row["platform"] == "x":
        return False
    if row["platform"] == "github" and row["doc_type"] == "github_readme":
        return True
    if row["platform"] in {"openai", "anthropic", "arxiv", "youtube", "pdf"}:
        return True
    if row["doc_type"] in {"web_page", "linked_web_page"}:
        return True
    return False


def _group_has_linked_artifact(rows: list[sqlite3.Row]) -> bool:
    return any(row["platform"] == "x" for row in rows) and any(
        _is_durable_artifact(row) for row in rows
    )


def _best_score(rows: list[sqlite3.Row]) -> float:
    scores = [
        float(row["overall_score"])
        for row in rows
        if row["overall_score"] is not None
    ]
    return max(scores) if scores else -1.0


def _is_x_to_non_x(source: sqlite3.Row, target: sqlite3.Row) -> bool:
    return source["platform"] == "x" and target["platform"] != "x"


def _candidate_url_key(url: str) -> str:
    if not url:
        return ""
    try:
        normalized = normalize_url(url)
    except ValueError:
        normalized = url.strip()
    parsed = urlsplit(normalized)
    host = (parsed.hostname or "").lower()
    if host in {"twitter.com", "mobile.twitter.com"}:
        host = "x.com"
    path = parsed.path.rstrip("/")
    if host == "github.com" and path.endswith(".git"):
        path = path[:-4]
    return urlunsplit((parsed.scheme.lower() or "https", host, path, parsed.query, ""))


def _best_canonical_url(rows: list[sqlite3.Row]) -> str:
    ranked = sorted(rows, key=_row_preference_key)
    return ranked[0]["canonical_url"] or ranked[0]["url"] or ""


def _best_label(rows: list[sqlite3.Row]) -> str:
    ranked = sorted(rows, key=_row_preference_key)
    row = ranked[0]
    return row["title"] or row["url"] or str(row["text_content"] or "")[:120]


def _row_preference_key(row: sqlite3.Row) -> tuple[int, int, float, int]:
    wrapper_penalty = 1 if _is_wrapper(row) else 0
    platform_penalty = 1 if row["platform"] == "x" else 0
    score = float(row["overall_score"] or 0.0)
    return (wrapper_penalty, platform_penalty, -score, int(row["document_id"]))


def _dominant_primary_category(rows: list[sqlite3.Row]) -> str:
    counts = Counter(row["primary_category"] or "-" for row in rows)
    return counts.most_common(1)[0][0]


def _secondary_category_names(row: sqlite3.Row) -> set[str]:
    raw = row["secondary_category_names"] or ""
    return {name for name in raw.split(",") if name}


def _secondary_confidence(row: sqlite3.Row, category: str) -> float | None:
    raw = row["secondary_categories"] or ""
    for item in raw.split(", "):
        if not item or ":" not in item:
            continue
        name, confidence_text = item.rsplit(":", 1)
        if name == category:
            return float(confidence_text)
    return None


def _is_wrapper(row: sqlite3.Row) -> bool:
    notes = set(detect_noise(row["text_content"] or ""))
    return bool(notes & WRAPPER_NOISE_NOTES)


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped


def _format_ids(ids: tuple[int, ...]) -> str:
    if not ids:
        return "-"
    return ", ".join(str(document_id) for document_id in ids)
