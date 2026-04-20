"""Import JSONL link exports into SQLite."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .db import connect, init_db
from .url_utils import normalize_and_classify


@dataclass(frozen=True)
class ImportSummary:
    input_path: Path
    db_path: Path
    rows_read: int
    inserted: int
    duplicates: int
    invalid: int


def import_links(input_path: Path | str, db_path: Path | str) -> ImportSummary:
    """Read WhatsApp links JSONL and import normalized unique links."""
    source = Path(input_path)
    database = Path(db_path)

    if not source.exists():
        raise FileNotFoundError(f"input file not found: {source}")

    init_db(database)

    rows_read = 0
    inserted = 0
    duplicates = 0
    invalid = 0

    with (
        closing(connect(database)) as conn,
        conn,
        source.open("r", encoding="utf-8") as handle,
    ):
        for line_number, line in enumerate(handle, start=1):
            rows_read += 1
            try:
                payload = _parse_jsonl_line(line)
                raw_url = _extract_url(payload)
                link = normalize_and_classify(raw_url)
            except (json.JSONDecodeError, TypeError, ValueError):
                invalid += 1
                continue

            was_inserted = _insert_link(
                conn=conn,
                raw_url=link.raw_url,
                normalized_url=link.normalized_url,
                platform=link.platform,
                domain=link.domain,
                source_path=str(source),
                source_line=line_number,
            )
            if was_inserted:
                inserted += 1
            else:
                duplicates += 1

    return ImportSummary(
        input_path=source,
        db_path=database,
        rows_read=rows_read,
        inserted=inserted,
        duplicates=duplicates,
        invalid=invalid,
    )


def _parse_jsonl_line(line: str) -> dict[str, Any]:
    payload = json.loads(line)
    if not isinstance(payload, dict):
        raise TypeError("JSONL row must be an object")
    return payload


def _extract_url(payload: dict[str, Any]) -> str:
    url = payload.get("url")
    if not isinstance(url, str):
        raise TypeError("row is missing a string url")
    return url


def _insert_link(
    conn: sqlite3.Connection,
    raw_url: str,
    normalized_url: str,
    platform: str,
    domain: str,
    source_path: str,
    source_line: int,
) -> bool:
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO links (
            raw_url,
            normalized_url,
            platform,
            domain,
            source_path,
            source_line
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (raw_url, normalized_url, platform, domain, source_path, source_line),
    )

    if cursor.rowcount == 1:
        return True

    conn.execute(
        """
        UPDATE links
        SET last_seen_at = CURRENT_TIMESTAMP
        WHERE normalized_url = ?
        """,
        (normalized_url,),
    )
    return False
