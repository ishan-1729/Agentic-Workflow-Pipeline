from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.categories import classify_documents, inspect_categories
from ai_link_ingestor.db import init_db
from ai_link_ingestor.document_quality import (
    detect_noise,
    format_duplicate_documents,
    format_document_quality,
    inspect_duplicate_documents,
    inspect_document_quality,
    mark_duplicate_documents,
    mark_noisy_documents,
)


class DocumentQualityTests(unittest.TestCase):
    def test_detect_noise_matches_site_chrome(self) -> None:
        notes = detect_noise("JavaScript is not available. Please enable JavaScript.")

        self.assertIn("browser JavaScript disabled page", notes)

    def test_mark_noisy_documents_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_quality_docs(db_path)

            first = mark_noisy_documents(db_path)
            second = mark_noisy_documents(db_path)

            self.assertEqual(first.reviewed, 2)
            self.assertEqual(first.marked_weak, 1)
            self.assertEqual(second.marked_weak, 0)

            with closing(sqlite3.connect(db_path)) as conn:
                statuses = conn.execute(
                    "SELECT id, quality_status, quality_notes FROM documents ORDER BY id"
                ).fetchall()

            self.assertEqual(statuses[0][1], "weak")
            self.assertIn("browser JavaScript disabled page", statuses[0][2])
            self.assertEqual(statuses[1][1], "ok")

    def test_inspect_document_quality_formats_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_quality_docs(db_path)
            classify_documents(db_path)
            mark_noisy_documents(db_path)

            output = format_document_quality(
                inspect_document_quality(db_path, only_noisy=True, limit=5)
            )

            self.assertIn("document_id: 1", output)
            self.assertIn("quality_status: weak", output)
            self.assertIn("primary_category:", output)
            self.assertIn("confidence:", output)

    def test_inspect_categories_can_exclude_weak_documents(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_quality_docs(db_path)
            classify_documents(db_path)
            mark_noisy_documents(db_path)

            all_rows = inspect_categories(db_path, category="platform_updates", limit=10)
            clean_rows = inspect_categories(
                db_path,
                category="platform_updates",
                clean_only=True,
                limit=10,
            )

            self.assertGreaterEqual(len(all_rows), len(clean_rows))
            self.assertTrue(all(row["document_id"] != 1 for row in clean_rows))

    def test_inspect_duplicate_documents_finds_url_and_text_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_duplicate_docs(db_path)

            output = format_duplicate_documents(
                inspect_duplicate_documents(db_path, limit=10)
            )

            self.assertIn("duplicate_reason: same_url", output)
            self.assertIn("duplicate_reason: similar_text_prefix", output)

    def test_mark_duplicate_documents_marks_duplicates_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_duplicate_docs(db_path)

            first = mark_duplicate_documents(db_path)
            second = mark_duplicate_documents(db_path)

            self.assertGreaterEqual(first.duplicate_groups, 2)
            self.assertGreaterEqual(first.documents_marked, 2)
            self.assertEqual(second.documents_marked, 0)
            with closing(sqlite3.connect(db_path)) as conn:
                weak_count = conn.execute(
                    "SELECT COUNT(*) FROM documents WHERE quality_status = 'weak'"
                ).fetchone()[0]
            self.assertGreaterEqual(weak_count, 2)


def _seed_quality_docs(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content, quality_status
            )
            VALUES
            (
                1, 'linked_tweet', 'x', 'https://x.com/i/article/1', NULL,
                'JavaScript is not available. Please enable JavaScript or switch browser.',
                'ok'
            ),
            (
                2, 'tweet', 'x', 'https://x.com/user/status/2', NULL,
                'Introducing a new memory context system for agents.',
                'ok'
            )
            """
        )


def _seed_duplicate_docs(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, canonical_url, text_content, quality_status
            )
            VALUES
            (
                1, 'tweet', 'x', 'https://x.com/a/status/1',
                'https://x.com/a/status/1',
                'This document has a unique body about agent orchestration.',
                'ok'
            ),
            (
                2, 'linked_tweet', 'x', 'https://x.com/a/status/1',
                'https://x.com/a/status/1',
                'This document has a unique body about agent orchestration.',
                'ok'
            ),
            (
                3, 'web_page', 'web', 'https://example.com/one',
                'https://example.com/one',
                'Repeated semantic prefix about memory context and knowledge management goes here with enough repeated words to exceed the prefix window before any unique suffix appears. repeated repeated repeated repeated repeated repeated repeated repeated repeated A.',
                'ok'
            ),
            (
                4, 'web_page', 'web', 'https://example.com/two',
                'https://example.com/two',
                'Repeated semantic prefix about memory context and knowledge management goes here with enough repeated words to exceed the prefix window before any unique suffix appears. repeated repeated repeated repeated repeated repeated repeated repeated repeated B.',
                'ok'
            )
            """
        )


if __name__ == "__main__":
    unittest.main()
