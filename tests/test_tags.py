from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.categories import classify_documents
from ai_link_ingestor.db import init_db, table_names
from ai_link_ingestor.tags import (
    INITIAL_TAGS,
    format_tag_inspection,
    format_tag_summary,
    inspect_tags,
    seed_tags,
    tag_documents,
    tag_summary,
)


class TaggingTests(unittest.TestCase):
    def test_schema_includes_tag_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)

            self.assertIn("tags", set(table_names(db_path)))
            self.assertIn("document_tags", set(table_names(db_path)))

    def test_seed_tags_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"

            first = seed_tags(db_path)
            second = seed_tags(db_path)

            self.assertEqual(first.inserted, len(INITIAL_TAGS))
            self.assertEqual(second.inserted, 0)
            self.assertEqual(second.total, len(INITIAL_TAGS))

    def test_tag_documents_uses_text_categories_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_tag_docs(db_path)
            classify_documents(db_path)

            result = tag_documents(db_path)

            self.assertEqual(result.documents_tagged, 2)
            self.assertGreaterEqual(result.assignments_added, 4)
            with closing(sqlite3.connect(db_path)) as conn:
                tags = conn.execute(
                    """
                    SELECT documents.id, tags.name
                    FROM document_tags
                    JOIN tags ON tags.id = document_tags.tag_id
                    JOIN documents ON documents.id = document_tags.document_id
                    ORDER BY documents.id, tags.name
                    """
                ).fetchall()

            by_doc = {}
            for document_id, tag in tags:
                by_doc.setdefault(document_id, set()).add(tag)
            self.assertIn("memory", by_doc[1])
            self.assertIn("context", by_doc[1])
            self.assertIn("agents", by_doc[1])
            self.assertIn("skills", by_doc[2])
            self.assertIn("claude_code", by_doc[2])

    def test_tagging_is_safe_to_rerun_and_formats_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_tag_docs(db_path)
            classify_documents(db_path)

            first = tag_documents(db_path)
            second = tag_documents(db_path)
            summary_output = format_tag_summary(*tag_summary(db_path))
            inspection_output = format_tag_inspection(
                inspect_tags(db_path, tag="memory", limit=5)
            )

            self.assertGreater(first.assignments_added, 0)
            self.assertEqual(second.assignments_added, 0)
            self.assertIn("tag summary:", summary_output)
            self.assertIn("memory:", summary_output)
            self.assertIn("tag: memory", inspection_output)

    def test_refined_hooks_harness_and_memory_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO documents (
                        id, doc_type, platform, url, title, text_content, quality_status
                    )
                    VALUES
                    (
                        1, 'github_readme', 'github', 'https://github.com/org/hooks',
                        'Hook docs',
                        'Lifecycle hooks, pre-tool hooks, post-tool hooks, callback handlers, and webhook setup.',
                        'ok'
                    ),
                    (
                        2, 'tweet', 'x', 'https://x.com/a/status/2', NULL,
                        'This mentions a curved UI icon but no lifecycle extension feature.',
                        'ok'
                    ),
                    (
                        3, 'paper', 'arxiv', 'https://arxiv.org/abs/3', 'Harness paper',
                        'A benchmark harness and agent environment framework for computer-use agents.',
                        'ok'
                    ),
                    (
                        4, 'tweet', 'x', 'https://x.com/a/status/4', NULL,
                        'A generic environment update with no evaluation framework details.',
                        'ok'
                    )
                    """
                )

            tag_documents(db_path)

            hooks = inspect_tags(db_path, tag="hooks", limit=10)
            harness = inspect_tags(db_path, tag="harness", limit=10)

            self.assertEqual([row["document_id"] for row in hooks], [1])
            self.assertEqual([row["document_id"] for row in harness], [3])

    def test_inspect_tags_filters_weak_confidence_and_primary_category(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_tag_docs(db_path)
            classify_documents(db_path)
            tag_documents(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute("UPDATE documents SET quality_status = 'weak' WHERE id = 1")

            rows = inspect_tags(
                db_path,
                tag="memory",
                exclude_weak=True,
                min_confidence=0.7,
                primary_category="memory_context",
                limit=10,
            )

            self.assertEqual(rows, [])


def _seed_tag_docs(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content, summary_text, quality_status
            )
            VALUES
            (
                1, 'tweet', 'x', 'https://x.com/a/status/1', NULL,
                'Agent memory context and retrieval workflow for Codex agents.',
                'Memory context for agents',
                'ok'
            ),
            (
                2, 'github_readme', 'github', 'https://github.com/org/skills',
                'Claude Code Skills',
                'Claude Code plugin with reusable skills, hooks, tools, and automation.',
                'Claude Code skills plugin',
                'ok'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO document_metadata (document_id, metadata_type, json_data)
            VALUES
            (1, 'source_fetch', '{"tool":"codex","kind":"context"}'),
            (2, 'github', '{"repo_name":"skills","hooks":true}')
            """
        )


if __name__ == "__main__":
    unittest.main()
