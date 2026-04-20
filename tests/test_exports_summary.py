from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.db import init_db
from ai_link_ingestor.exports import (
    export_github_jsonl,
    export_jsonl,
    export_markdown,
    fetch_export_records,
)
from ai_link_ingestor.summary import format_summary, get_summary


class ExportSummaryTests(unittest.TestCase):
    def test_summary_counts_links_fetches_statuses_and_platforms(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_export_db(db_path)

            summary = get_summary(db_path)

            self.assertEqual(summary.total_links, 3)
            self.assertEqual(summary.total_fetched, 2)
            self.assertEqual(summary.total_success, 1)
            self.assertEqual(summary.total_failed, 1)
            self.assertEqual(summary.counts_by_platform, {"github": 1, "web": 1, "x": 1})
            formatted = format_summary(summary)
            self.assertIn("total links: 3", formatted)
            self.assertIn("  - x: 1", formatted)

    def test_exports_records_to_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            output_path = root / "exports" / "links.jsonl"
            _seed_export_db(db_path)

            result = export_jsonl(db_path=db_path, output_path=output_path)

            self.assertEqual(result.records_exported, 2)
            records = [
                json.loads(line)
                for line in output_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(records[0]["link_id"], 1)
            self.assertEqual(records[0]["text_content"], "README text")
            self.assertEqual(records[0]["clean_main_text"], "README text")
            self.assertEqual(records[0]["combined_text"], "README text")
            self.assertEqual(records[1]["combined_context"], "Combined context")
            self.assertEqual(records[1]["extracted_links_json"], ["https://example.com/post"])
            self.assertEqual(records[1]["linked_contents_json"][0]["platform"], "web")
            self.assertEqual(records[0]["repo_owner"], "owner")
            self.assertEqual(records[0]["repo_name"], "repo")
            self.assertEqual(records[1]["x_post_id"], "123")
            self.assertEqual(records[1]["x_media_urls_json"], ["https://pbs.twimg.com/a.jpg"])
            self.assertEqual(records[1]["quoted_post_id"], "456")
            self.assertEqual(records[1]["quoted_text"], "Quoted tweet")

    def test_exports_records_to_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            output_path = root / "exports" / "links.md"
            _seed_export_db(db_path)

            result = export_markdown(db_path=db_path, output_path=output_path)

            self.assertEqual(result.records_exported, 2)
            markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("# Exported Links", markdown)
            self.assertIn("## Link 1: github", markdown)
            self.assertIn("- repo_owner: owner", markdown)
            self.assertIn("## Link 2: x", markdown)
            self.assertIn("- x_post_id: 123", markdown)
            self.assertIn("Combined context", markdown)

    def test_exports_meaningful_github_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            output_path = root / "exports" / "github_repos.jsonl"
            _seed_export_db(db_path)

            result = export_github_jsonl(db_path=db_path, output_path=output_path)

            self.assertEqual(result.records_exported, 1)
            record = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(record["link_id"], 1)
            self.assertEqual(record["repo_owner"], "owner")
            self.assertEqual(record["repo_name"], "repo")
            self.assertEqual(record["readme_text"], "README text")
            self.assertNotIn("Notifications", record["readme_text"])

    def test_fetch_export_records_returns_complete_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_export_db(db_path)

            records = list(fetch_export_records(db_path))

            self.assertEqual(
                set(records[0]),
                {
                    "link_id",
                    "original_url",
                    "platform",
                    "status",
                    "title",
                    "final_url",
                    "text_content",
                    "clean_main_text",
                    "combined_text",
                    "extracted_links_json",
                    "linked_contents_json",
                    "combined_context",
                    "raw_html_path",
                    "raw_response_path",
                    "repo_owner",
                    "repo_name",
                    "repo_description",
                    "x_post_id",
                    "x_author",
                    "x_created_at",
                    "x_media_urls_json",
                    "quoted_post_id",
                    "quoted_text",
                    "quoted_author",
                    "quoted_created_at",
                },
            )


def _seed_export_db(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES
            (1, 'https://github.com/owner/repo', 'https://github.com/owner/repo', 'github', 'github.com'),
            (2, 'https://x.com/user/status/123', 'https://x.com/user/status/123', 'x', 'x.com'),
            (3, 'https://example.com', 'https://example.com', 'web', 'example.com')
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                link_id, final_url, title, main_text, clean_main_text, combined_text,
                extracted_links_json, linked_contents_json, combined_context,
                raw_html_path, status_code,
                fetch_status, repo_owner, repo_name, repo_description, fetched_at
            )
            VALUES (
                1, 'https://github.com/owner/repo', 'Repo title',
                'Notifications Fork Star README text',
                'README text',
                'README text',
                '[]',
                '[]',
                'README text',
                'data/cache/repo.html', 200, 'success', 'owner', 'repo',
                'Repository description', '2026-04-12 01:00:00'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                link_id, final_url, main_text, clean_main_text, combined_text,
                extracted_links_json, linked_contents_json, combined_context,
                raw_response_path, raw_html_path,
                status_code, fetch_status, x_post_id, x_author, x_created_at,
                x_media_urls_json, quoted_post_id, quoted_text, quoted_author,
                quoted_created_at, fetched_at
            )
            VALUES (
                2, 'https://twitter.com/user/status/123', 'Tweet text', 'Tweet text',
                'Main tweet:\nTweet text\n\nQuoted tweet:\nQuoted tweet',
                '["https://example.com/post"]',
                '[{"url":"https://example.com/post","platform":"web","extracted_text":"Linked content","title":"Linked title"}]',
                'Combined context',
                'data/cache/x-post-123.json', 'data/cache/x-post-123.json',
                200, 'failed', '123', 'user', '2026-04-12T00:00:00Z',
                '["https://pbs.twimg.com/a.jpg"]', '456', 'Quoted tweet',
                'quoted_user', '2026-04-11T00:00:00Z', '2026-04-12 02:00:00'
            )
            """
        )


if __name__ == "__main__":
    unittest.main()
