from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.db import init_db
from ai_link_ingestor.inspector import (
    TEXT_PREVIEW_LIMIT,
    format_fetch_rows,
    inspect_fetches,
)


class InspectFetchesTests(unittest.TestCase):
    def test_returns_most_recent_fetched_rows_with_text_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)
            long_text = " ".join(["word"] * 120)

            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (id, raw_url, normalized_url, platform, domain)
                    VALUES
                    (1, 'https://old.example.com', 'https://old.example.com', 'web', 'old.example.com'),
                    (2, 'https://new.example.com', 'https://new.example.com', 'web', 'new.example.com')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO link_fetches (
                        link_id, final_url, title, main_text, clean_main_text,
                        combined_text, raw_html_path,
                        status_code, fetch_status, fetched_at
                    )
                    VALUES
                    (1, 'https://old.example.com/final', 'Old title', 'Old text',
                     'Old clean text', 'Old combined text',
                     'data/cache/old.html', 200, 'success', '2026-04-12 01:00:00'),
                    (2, 'https://new.example.com/final', 'New title', ?,
                     'Clean preview text', 'Combined preview text',
                     'data/cache/new.html', 200, 'success', '2026-04-12 02:00:00')
                    """,
                    (long_text,),
                )

            rows = inspect_fetches(db_path=db_path, limit=1)

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].link_id, 2)
            self.assertEqual(rows[0].original_url, "https://new.example.com")
            self.assertEqual(rows[0].status, "success")
            self.assertEqual(rows[0].title, "New title")
            self.assertEqual(rows[0].final_url, "https://new.example.com/final")
            self.assertEqual(rows[0].raw_html_path, "data/cache/new.html")
            self.assertEqual(rows[0].clean_text_preview, "Clean preview text")
            self.assertEqual(rows[0].combined_text_preview, "Combined preview text")
            self.assertLessEqual(len(rows[0].text_preview), TEXT_PREVIEW_LIMIT)

    def test_formats_rows_for_terminal(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (id, raw_url, normalized_url, platform, domain)
                    VALUES (1, 'https://example.com', 'https://example.com', 'web', 'example.com')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO link_fetches (
                        link_id, final_url, title, main_text, clean_main_text,
                        combined_text, raw_html_path,
                        status_code, fetch_status, fetched_at
                    )
                    VALUES (
                        1, 'https://example.com/final', NULL, 'Some raw extracted text',
                        'Some clean extracted text',
                        'Some combined extracted text',
                        'data/cache/example.html', 200, 'success', '2026-04-12 01:00:00'
                    )
                    """
                )

            output = format_fetch_rows(inspect_fetches(db_path=db_path, limit=5))

            self.assertIn("1. link_id: 1", output)
            self.assertIn("original_url: https://example.com", output)
            self.assertIn("status: success", output)
            self.assertIn("title: -", output)
            self.assertIn("final_url: https://example.com/final", output)
            self.assertIn("raw_html_path: data/cache/example.html", output)
            self.assertIn("raw_text_preview: Some raw extracted text", output)
            self.assertIn("clean_text_preview: Some clean extracted text", output)
            self.assertIn("combined_text_preview: Some combined extracted text", output)

    def test_formats_github_rows_with_repo_fields_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (id, raw_url, normalized_url, platform, domain)
                    VALUES (1, 'https://github.com/owner/repo', 'https://github.com/owner/repo', 'github', 'github.com')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO link_fetches (
                        link_id, final_url, title, main_text, clean_main_text, combined_text,
                        raw_html_path, status_code, fetch_status, repo_owner,
                        repo_name, repo_description, quoted_post_id, quoted_text,
                        quoted_author, quoted_created_at, fetched_at
                    )
                    VALUES (
                        1, 'https://github.com/owner/repo', 'Repo title',
                        'Clean README text', 'Clean README text',
                        'Clean README text',
                        'data/cache/repo.html', 200, 'success', 'owner',
                        'repo', 'Description', NULL, NULL, NULL, NULL,
                        '2026-04-12 01:00:00'
                    )
                    """
                )

            output = format_fetch_rows(inspect_fetches(db_path=db_path, limit=5))

            self.assertIn("repo_owner: owner", output)
            self.assertIn("repo_name: repo", output)
            self.assertIn("repo_description: Description", output)
            self.assertIn("clean_text_preview: Clean README text", output)
            self.assertNotIn("raw_text_preview:", output)

    def test_formats_quoted_tweet_fields_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (id, raw_url, normalized_url, platform, domain)
                    VALUES (1, 'https://x.com/user/status/123', 'https://x.com/user/status/123', 'x', 'x.com')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO link_fetches (
                        link_id, final_url, main_text, clean_main_text, combined_text,
                        linked_contents_json, combined_context, raw_html_path,
                        status_code, fetch_status, quoted_post_id, quoted_text,
                        quoted_author, quoted_created_at, fetched_at
                    )
                    VALUES (
                        1, 'https://twitter.com/user/status/123', 'Main tweet',
                        'Main tweet', 'Main tweet:\nMain tweet\n\nQuoted tweet:\nQuoted tweet text',
                        '[{"url":"https://example.com","platform":"web","extracted_text":"Linked content text","title":"Linked title"}]',
                        'Main tweet:\nMain tweet\n\nQuoted tweet:\nQuoted tweet text\n\nLinked content:\nLinked content text',
                        'data/cache/x-post-123.json', 200, 'success',
                        '456', 'Quoted tweet text', 'quoted_user',
                        '2026-04-11T00:00:00Z', '2026-04-12 01:00:00'
                    )
                    """
                )

            output = format_fetch_rows(inspect_fetches(db_path=db_path, limit=5))

            self.assertIn("quoted_post_id: 456", output)
            self.assertIn("quoted_author: quoted_user", output)
            self.assertIn("quoted_text_preview: Quoted tweet text", output)
            self.assertIn("combined_text_preview: Main tweet: Main tweet Quoted tweet: Quoted tweet text", output)
            self.assertIn("combined_context_preview: Main tweet: Main tweet Quoted tweet: Quoted tweet text Linked content: Linked content text", output)
            self.assertIn("linked_content_preview: https://example.com Linked title Linked content text", output)


if __name__ == "__main__":
    unittest.main()
