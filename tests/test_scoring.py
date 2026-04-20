from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.categories import classify_documents
from ai_link_ingestor.db import init_db, table_names
from ai_link_ingestor.scoring import (
    format_scores,
    format_top_items,
    inspect_scores,
    score_documents,
    top_items,
)


class DocumentScoringTests(unittest.TestCase):
    def test_schema_includes_document_scores(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)

            self.assertIn("document_scores", set(table_names(db_path)))

    def test_scores_clean_documents_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_scoring_docs(db_path)
            classify_documents(db_path)

            first = score_documents(
                db_path,
                category="memory_context",
                primary_only=True,
                min_confidence=0.7,
            )
            second = score_documents(
                db_path,
                category="memory_context",
                primary_only=True,
                min_confidence=0.7,
            )

            self.assertEqual(first.documents_scored, 1)
            self.assertEqual(first.scores_added, 1)
            self.assertEqual(second.scores_added, 0)

    def test_inspect_scores_and_top_items_format_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_scoring_docs(db_path)
            classify_documents(db_path)
            score_documents(db_path)

            score_output = format_scores(inspect_scores(db_path, limit=5))
            top_output = format_top_items(
                top_items(db_path, category="memory_context", limit=1)
            )

            self.assertIn("overall_score:", score_output)
            self.assertIn("workflow_relevance_score:", score_output)
            self.assertIn("1. document_id:", top_output)
            self.assertIn("short_reason:", top_output)

    def test_top_items_filters_low_scores_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_scoring_docs(db_path)
            classify_documents(db_path)
            score_documents(db_path, clean_only=False)

            strict_rows = top_items(db_path, category="platform_updates", limit=5)
            loose_rows = top_items(
                db_path,
                category="platform_updates",
                limit=5,
                min_score=0.0,
                clean_only=False,
            )

            self.assertEqual(strict_rows, [])
            self.assertGreaterEqual(len(loose_rows), 1)

    def test_wrapper_documents_score_zero_even_when_not_marked_weak(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_wrapper_scoring_doc(db_path)

            result = score_documents(
                db_path,
                category="skills_extensions",
                primary_only=True,
                clean_only=False,
            )
            rows = inspect_scores(
                db_path,
                category="skills_extensions",
                min_score=0.0,
                primary_only=True,
                clean_only=False,
            )

            self.assertEqual(result.documents_scored, 1)
            self.assertEqual(rows[0]["overall_score"], 0.0)
            self.assertIn("excluded wrapper/no-JS artifact", rows[0]["score_notes"])


def _seed_scoring_docs(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content,
                summary_text, quality_status
            )
            VALUES
            (
                1, 'github_readme', 'github', 'https://github.com/org/memory',
                'Memory repo',
                'Persistent memory context database for AI coding agents. Features installation usage workflow examples. 12k stars and community contributors.',
                'Persistent memory for agents',
                'ok'
            ),
            (
                2, 'tweet', 'x', 'https://x.com/user/status/2',
                NULL,
                'JavaScript is not available. Please enable JavaScript.',
                NULL,
                'weak'
            )
            """
        )


def _seed_wrapper_scoring_doc(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.executescript(
            """
            INSERT INTO categories (id, name, description)
            VALUES (1, 'skills_extensions', 'Agent skills and extensions');

            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content,
                summary_text, quality_status
            )
            VALUES (
                1, 'linked_tweet', 'x', 'https://x.com/i/article/1',
                NULL,
                'JavaScript is not available. Please enable JavaScript or switch to a supported browser.',
                NULL,
                'ok'
            );

            INSERT INTO document_categories (
                document_id, category_id, confidence, is_primary
            )
            VALUES (1, 1, 0.90, 1);
            """
        )


if __name__ == "__main__":
    unittest.main()
