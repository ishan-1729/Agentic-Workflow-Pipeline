from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.cli import build_parser
from ai_link_ingestor.db import init_db
from ai_link_ingestor.pipeline import (
    format_pipeline_result,
    latest_whatsapp_export,
    refresh_category,
    run_daily_update,
    run_semantic_step,
)


class PipelineTests(unittest.TestCase):
    def test_daily_update_with_no_fetch_work_is_incremental_noop_downstream(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            cache_dir = root / "cache"
            input_dir = root / "input"
            input_dir.mkdir()
            export_path = input_dir / "whatsapp_links.jsonl"
            export_path.write_text(
                json.dumps({"url": "https://example.com/a"}) + "\n",
                encoding="utf-8",
            )

            result = run_daily_update(
                db_path=db_path,
                input_path=None,
                input_dir=input_dir,
                cache_dir=cache_dir,
                limit=0,
            )
            output = format_pipeline_result(result)

            self.assertIn("pipeline: daily-update", output)
            self.assertIn("step: import", output)
            self.assertIn("inserted: 1", output)
            self.assertIn("selected: 0", output)
            self.assertIn("documents_scored: 0", output)
            with closing(sqlite3.connect(db_path)) as conn:
                self.assertEqual(_count(conn, "links"), 1)
                self.assertEqual(_count(conn, "documents"), 0)
                self.assertEqual(_count(conn, "document_scores"), 0)

            second = run_daily_update(
                db_path=db_path,
                input_path=None,
                input_dir=input_dir,
                cache_dir=cache_dir,
                limit=0,
            )
            self.assertIn("duplicates: 1", format_pipeline_result(second))

    def test_semantic_step_can_scope_to_changed_link_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_two_successful_fetches(db_path)

            empty = run_semantic_step(db_path, link_ids=())
            first = run_semantic_step(db_path, link_ids=(1,))

            self.assertEqual(empty.counts["documents"], 0)
            self.assertEqual(first.counts["documents"], 1)
            with closing(sqlite3.connect(db_path)) as conn:
                urls = [
                    row[0]
                    for row in conn.execute(
                        "SELECT url FROM documents ORDER BY id"
                    ).fetchall()
                ]

            self.assertEqual(urls, ["https://example.com/a"])

    def test_daily_update_scores_existing_unscored_documents_without_fetching(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            cache_dir = root / "cache"
            input_dir = root / "input"
            input_dir.mkdir()
            export_path = input_dir / "whatsapp_links.jsonl"
            export_path.write_text("", encoding="utf-8")
            _seed_categorized_documents(db_path)

            result = run_daily_update(
                db_path=db_path,
                input_path=export_path,
                input_dir=input_dir,
                cache_dir=cache_dir,
                limit=0,
            )
            output = format_pipeline_result(result)

            self.assertIn("selected: 0", output)
            self.assertIn("documents_scored: 2", output)
            with closing(sqlite3.connect(db_path)) as conn:
                self.assertEqual(_count(conn, "document_scores"), 2)

    def test_strict_new_only_skips_old_fetch_and_scoring_backlog(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            cache_dir = root / "cache"
            input_dir = root / "input"
            input_dir.mkdir()
            export_path = input_dir / "whatsapp_links.jsonl"
            export_path.write_text(
                json.dumps({"url": "https://example.com/new"}) + "\n",
                encoding="utf-8",
            )
            _seed_pending_link_and_unscored_doc(db_path)

            result = run_daily_update(
                db_path=db_path,
                input_path=export_path,
                input_dir=input_dir,
                cache_dir=cache_dir,
                limit=0,
                strict_new_only=True,
            )
            output = format_pipeline_result(result)

            self.assertIn("pipeline: daily-update:strict-new-only", output)
            self.assertIn("step: mode:strict-new-only", output)
            self.assertIn("newly_inserted_links: 1", output)
            self.assertIn("old_pending_fetch_links_skipped: 1", output)
            self.assertIn("old_unscored_docs_skipped: 1", output)
            self.assertIn("old_backlog_rows_skipped:", output)
            self.assertIn("selected: 0", output)
            self.assertIn("documents_scored: 0", output)
            with closing(sqlite3.connect(db_path)) as conn:
                self.assertEqual(_count(conn, "document_scores"), 0)

    def test_refresh_category_only_runs_downstream_for_matching_documents(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_categorized_documents(db_path)

            result = refresh_category(db_path, "memory_context")
            output = format_pipeline_result(result)

            self.assertIn("pipeline: refresh-category:memory_context", output)
            self.assertIn("documents_classified: 1", output)
            self.assertIn("documents_tagged: 1", output)
            self.assertIn("documents_scored: 1", output)

    def test_latest_whatsapp_export_uses_newest_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            input_dir = Path(tmpdir)
            older = input_dir / "older.jsonl"
            newer = input_dir / "newer.jsonl"
            older.write_text("{}\n", encoding="utf-8")
            newer.write_text("{}\n", encoding="utf-8")
            older.touch()
            newer.touch()

            self.assertEqual(latest_whatsapp_export(input_dir), newer)

    def test_pipeline_commands_are_registered(self) -> None:
        parser = build_parser()

        self.assertEqual(parser.parse_args(["run-daily-update"]).command, "run-daily-update")
        self.assertTrue(
            parser.parse_args(["run-daily-update", "--strict-new-only"]).strict_new_only
        )
        self.assertEqual(parser.parse_args(["run-full-rebuild"]).command, "run-full-rebuild")
        self.assertEqual(
            parser.parse_args(["refresh-category", "memory_context"]).command,
            "refresh-category",
        )
        self.assertEqual(
            parser.parse_args(["refresh-platform", "github"]).command,
            "refresh-platform",
        )


def _seed_two_successful_fetches(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES
                (1, 'https://example.com/a', 'https://example.com/a', 'web', 'example.com'),
                (2, 'https://example.com/b', 'https://example.com/b', 'web', 'example.com')
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                id, link_id, final_url, title, main_text, clean_main_text,
                status_code, fetch_status
            )
            VALUES
                (1, 1, 'https://example.com/a', 'A', 'Article A', 'Article A', 200, 'success'),
                (2, 2, 'https://example.com/b', 'B', 'Article B', 'Article B', 200, 'success')
            """
        )


def _seed_categorized_documents(db_path: Path) -> None:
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
                    'Agent memory context and retrieval workflow.',
                    'ok'
                ),
                (
                    2, 'github_readme', 'github', 'https://github.com/org/repo', 'Repo',
                    'Reusable skill plugin for agents.',
                    'ok'
                )
            """
        )
        conn.execute(
            """
            INSERT INTO categories (id, name, description)
            VALUES
                (1, 'memory_context', 'Memory'),
                (2, 'skills_extensions', 'Skills')
            """
        )
        conn.execute(
            """
            INSERT INTO document_categories (document_id, category_id, confidence, is_primary)
            VALUES
                (1, 1, 0.9, 1),
                (2, 2, 0.9, 1)
            """
        )


def _seed_pending_link_and_unscored_doc(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES
                (1, 'https://example.com/pending', 'https://example.com/pending', 'web', 'example.com')
            """
        )
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content, quality_status
            )
            VALUES (
                1, 'tweet', 'x', 'https://x.com/a/status/1', NULL,
                'Agent memory context and retrieval workflow.',
                'ok'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO categories (id, name, description)
            VALUES (1, 'memory_context', 'Memory')
            """
        )
        conn.execute(
            """
            INSERT INTO document_categories (document_id, category_id, confidence, is_primary)
            VALUES (1, 1, 0.9, 1)
            """
        )


def _count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])


if __name__ == "__main__":
    unittest.main()
