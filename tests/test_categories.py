from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.categories import (
    INITIAL_CATEGORIES,
    category_summary,
    classify_documents,
    format_category_inspection,
    format_category_summary,
    inspect_categories,
    inspect_uncertain_categories,
    seed_categories,
)
from ai_link_ingestor.db import init_db, table_names


class CategoryClassificationTests(unittest.TestCase):
    def test_schema_includes_category_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)

            self.assertIn("categories", set(table_names(db_path)))
            self.assertIn("document_categories", set(table_names(db_path)))

    def test_seed_categories_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"

            first = seed_categories(db_path)
            second = seed_categories(db_path)

            self.assertEqual(first.inserted, len(INITIAL_CATEGORIES))
            self.assertEqual(second.inserted, 0)
            self.assertEqual(second.total, len(INITIAL_CATEGORIES))

    def test_classify_documents_assigns_primary_and_secondary_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)

            result = classify_documents(db_path)

            self.assertEqual(result.documents_classified, 3)
            self.assertGreaterEqual(result.assignments_added, 3)
            with closing(sqlite3.connect(db_path)) as conn:
                rows = conn.execute(
                    """
                    SELECT documents.id, categories.name, document_categories.is_primary
                    FROM document_categories
                    JOIN categories ON categories.id = document_categories.category_id
                    JOIN documents ON documents.id = document_categories.document_id
                    ORDER BY documents.id, document_categories.is_primary DESC, categories.name
                    """
                ).fetchall()

            primary = {
                document_id: name
                for document_id, name, is_primary in rows
                if is_primary == 1
            }
            self.assertEqual(primary[1], "memory_context")
            self.assertEqual(primary[2], "research_papers")
            self.assertIn(primary[3], {"agent_orchestration", "skills_extensions"})

    def test_classification_is_safe_to_rerun(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)

            first = classify_documents(db_path)
            second = classify_documents(db_path)

            self.assertGreater(first.assignments_added, 0)
            self.assertEqual(second.assignments_added, 0)
            self.assertEqual(first.assignments_total, second.assignments_total)

    def test_category_summary_formats_counts_and_samples(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)
            classify_documents(db_path)

            output = format_category_summary(*category_summary(db_path))

            self.assertIn("category summary:", output)
            self.assertIn("memory_context:", output)
            self.assertIn("sample classified documents:", output)

    def test_category_summary_filters_weak_samples_for_ranking_readiness(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)
            classify_documents(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute("UPDATE documents SET quality_status = 'weak' WHERE id = 1")

            _counts, samples = category_summary(
                db_path,
                exclude_weak=True,
                primary_only=True,
                min_confidence=0.7,
            )

            self.assertTrue(all(row["document_id"] != 1 for row in samples))
            self.assertTrue(all(row["is_primary"] == 1 for row in samples))
            self.assertTrue(all(row["confidence"] >= 0.7 for row in samples))

    def test_inspect_categories_filters_and_formats_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)
            classify_documents(db_path)

            rows = inspect_categories(
                db_path,
                category="memory_context",
                platform="x",
                primary_only=True,
                min_confidence=0.4,
                limit=10,
            )
            output = format_category_inspection(rows)

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["document_id"], 1)
            self.assertIn("primary_category: memory_context", output)
            self.assertIn("secondary_categories:", output)
            self.assertIn("preview:", output)

    def test_inspect_categories_supports_primary_confidence_and_exclude_weak(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)
            classify_documents(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute("UPDATE documents SET quality_status = 'weak' WHERE id = 1")

            rows = inspect_categories(
                db_path,
                category="memory_context",
                primary_only=True,
                min_confidence=0.7,
                exclude_weak=True,
                limit=10,
            )

            self.assertEqual(rows, [])

    def test_inspect_uncertain_categories_shows_low_confidence_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_documents(db_path)
            classify_documents(db_path)

            rows = inspect_uncertain_categories(db_path, limit=10)
            output = format_category_inspection(rows)

            self.assertGreaterEqual(len(rows), 1)
            confidences = [row["primary_confidence"] or 0.0 for row in rows]
            self.assertEqual(confidences, sorted(confidences))
            self.assertIn("confidence:", output)


def _seed_documents(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content, quality_status
            )
            VALUES
            (
                1, 'tweet', 'x', 'https://x.com/a/status/1', NULL,
                'A memory and context database for agents with retrieval and knowledge graph support.',
                'ok'
            ),
            (
                2, 'paper', 'arxiv', 'https://arxiv.org/abs/1', 'Research paper',
                'arXiv paper abstract about verifier evaluation benchmarks and metrics.',
                'ok'
            ),
            (
                3, 'github_readme', 'github', 'https://github.com/org/repo', 'Agent plugin',
                'A plugin with reusable skills for multi-agent orchestration and CLI automation.',
                'ok'
            )
            """
        )


if __name__ == "__main__":
    unittest.main()
