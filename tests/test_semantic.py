from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.db import init_db, table_names
from ai_link_ingestor.semantic import (
    backfill_documents,
    format_document_relations,
    format_documents,
    format_semantic_summary,
    get_semantic_summary,
    inspect_document_relations,
    inspect_documents,
)


class SemanticLayerTests(unittest.TestCase):
    def test_schema_includes_semantic_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)

            self.assertTrue(
                {
                    "documents",
                    "document_relations",
                    "document_metadata",
                    "workflow_entries",
                }.issubset(set(table_names(db_path)))
            )

    def test_backfills_documents_relations_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_semantic_db(db_path)

            result = backfill_documents(db_path)

            self.assertEqual(result.documents, 4)
            self.assertEqual(result.relations, 2)
            self.assertEqual(result.metadata, 6)

            with closing(sqlite3.connect(db_path)) as conn:
                documents = conn.execute(
                    """
                    SELECT doc_type, platform, url, author, published_at, text_content,
                           parent_document_id, quality_status
                    FROM documents
                    ORDER BY id
                    """
                ).fetchall()
                relations = conn.execute(
                    """
                    SELECT relation_type, anchor_url
                    FROM document_relations
                    ORDER BY id
                    """
                ).fetchall()

            self.assertEqual(
                [row[0] for row in documents],
                ["github_readme", "tweet", "quoted_tweet", "linked_web_page"],
            )
            self.assertEqual(documents[0][1], "github")
            self.assertIn("README text", documents[0][5])
            self.assertEqual(documents[1][3], "main_author")
            self.assertIn("Main tweet", documents[1][5])
            self.assertEqual(documents[2][3], "quoted_author")
            self.assertEqual(documents[2][6], 2)
            self.assertEqual(relations[0][0], "quotes")
            self.assertEqual(relations[1][0], "links_to")
            self.assertEqual(relations[1][1], "https://example.com/article")

    def test_backfill_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_semantic_db(db_path)

            first = backfill_documents(db_path)
            second = backfill_documents(db_path)

            self.assertEqual(first.documents, 4)
            self.assertEqual(second.documents, 0)
            self.assertEqual(second.relations, 0)
            self.assertEqual(second.metadata, 0)

    def test_formats_semantic_inspection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_semantic_db(db_path)
            backfill_documents(db_path)

            summary = format_semantic_summary(get_semantic_summary(db_path))
            docs = format_documents(inspect_documents(db_path, platform="x", limit=5))
            relations = format_document_relations(inspect_document_relations(db_path, limit=5))

            self.assertIn("documents: 4", summary)
            self.assertIn("tweet: 1", summary)
            self.assertIn("doc_type: tweet", docs)
            self.assertIn("relation_type: quotes", relations)
            self.assertIn("relation_type: links_to", relations)


def _seed_semantic_db(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES
            (1, 'https://github.com/owner/repo', 'https://github.com/owner/repo', 'github', 'github.com'),
            (2, 'https://x.com/main/status/123', 'https://x.com/main/status/123', 'x', 'x.com')
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                id, link_id, final_url, title, main_text, clean_main_text,
                combined_text, combined_context, raw_html_path, status_code,
                fetch_status, repo_owner, repo_name, repo_description
            )
            VALUES (
                10, 1, 'https://github.com/owner/repo', 'Repo title',
                'README text', 'README text', 'README text', 'README text',
                'data/cache/repo.html', 200, 'success', 'owner', 'repo',
                'Repository description'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                id, link_id, final_url, main_text, clean_main_text, combined_text,
                combined_context, raw_response_path, raw_html_path, status_code,
                fetch_status, x_post_id, x_author, x_created_at,
                quoted_post_id, quoted_text, quoted_author, quoted_created_at,
                extracted_links_json, linked_contents_json
            )
            VALUES (
                20, 2, 'https://twitter.com/main/status/123',
                'Main tweet', 'Main tweet',
                'Main tweet:\nMain tweet\n\nQuoted tweet:\nQuoted tweet',
                'Main tweet:\nMain tweet\n\nQuoted tweet:\nQuoted tweet\n\nLinked content:\nLinked article',
                'data/cache/x-post-123.json', 'data/cache/x-post-123.json',
                200, 'success', '123', 'main_author', '2026-04-15T00:00:00Z',
                '456', 'Quoted tweet', 'quoted_author', '2026-04-14T00:00:00Z',
                '["https://example.com/article"]',
                ?
            )
            """,
            (
                json.dumps(
                    [
                        {
                            "url": "https://example.com/article",
                            "platform": "web",
                            "title": "Linked article",
                            "extracted_text": "Linked article text",
                        }
                    ]
                ),
            ),
        )


if __name__ == "__main__":
    unittest.main()
