from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.db import init_db
from ai_link_ingestor.semantic_enrichment import enrich_links


class SemanticEnrichmentTests(unittest.TestCase):
    def test_enrich_links_inserts_fetches_documents_and_relations(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            _seed_tweet_document(db_path, "Read https://t.co/example")

            def fake_fetch(link_ids: list[int]) -> None:
                with closing(sqlite3.connect(db_path)) as conn, conn:
                    for link_id in link_ids:
                        url = conn.execute(
                            "SELECT normalized_url FROM links WHERE id = ?",
                            (link_id,),
                        ).fetchone()[0]
                        conn.execute(
                            """
                            INSERT INTO link_fetches (
                                link_id, final_url, title, main_text, clean_main_text,
                                combined_text, combined_context, raw_html_path,
                                status_code, fetch_status
                            )
                            VALUES (?, ?, 'Example title', 'Example content',
                                    'Example content', 'Example content',
                                    'Example content', 'data/cache/example.html',
                                    200, 'success')
                            """,
                            (link_id, url),
                        )

            result = enrich_links(
                db_path=db_path,
                cache_dir=root / "cache",
                expand_url=lambda _url, _timeout: "https://example.com/article",
                fetch_inserted_links=fake_fetch,
            )

            self.assertEqual(result.new_links, 1)
            self.assertEqual(result.fetched_links, 1)
            self.assertEqual(result.new_documents, 1)
            self.assertEqual(result.new_relations, 1)

            with closing(sqlite3.connect(db_path)) as conn:
                relation = conn.execute(
                    """
                    SELECT relation_type, anchor_url
                    FROM document_relations
                    """
                ).fetchone()
                target = conn.execute(
                    """
                    SELECT doc_type, platform, text_content
                    FROM documents
                    WHERE doc_type = 'web_page'
                    """
                ).fetchone()

            self.assertEqual(relation, ("links_to", "https://example.com/article"))
            self.assertEqual(target, ("web_page", "web", "Example content"))

    def test_enrich_links_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            _seed_existing_link_and_documents(db_path)

            first = enrich_links(db_path=db_path, cache_dir=root / "cache")
            second = enrich_links(db_path=db_path, cache_dir=root / "cache")

            self.assertEqual(first.new_links, 0)
            self.assertEqual(first.new_relations, 1)
            self.assertEqual(second.new_links, 0)
            self.assertEqual(second.new_documents, 0)
            self.assertEqual(second.new_relations, 0)


def _seed_tweet_document(db_path: Path, text: str) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, text_content, quality_status
            )
            VALUES (1, 'tweet', 'x', 'https://x.com/user/status/1', ?, 'ok')
            """,
            (text,),
        )


def _seed_existing_link_and_documents(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES (10, 'https://example.com/article', 'https://example.com/article', 'web', 'example.com')
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                id, link_id, final_url, main_text, clean_main_text,
                status_code, fetch_status
            )
            VALUES (20, 10, 'https://example.com/article', 'Example content',
                    'Example content', 200, 'success')
            """
        )
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, text_content, quality_status
            )
            VALUES (1, 'tweet', 'x', 'https://x.com/user/status/1',
                    'Read https://example.com/article', 'ok')
            """
        )
        conn.execute(
            """
            INSERT INTO documents (
                id, source_link_id, fetch_id, doc_type, platform, url,
                text_content, quality_status
            )
            VALUES (2, 10, 20, 'web_page', 'web', 'https://example.com/article',
                    'Example content', 'ok')
            """
        )


if __name__ == "__main__":
    unittest.main()
