from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.db import init_db
from ai_link_ingestor.workflows import (
    WorkflowExtractionConfig,
    build_workflow_extractor,
    extract_top_workflows,
    extract_workflows,
    format_workflows,
    inspect_workflows,
    load_workflow_config,
)


class FakeWorkflowExtractor:
    def __init__(self) -> None:
        self.link_ids: list[int] = []

    def extract(self, record: dict[str, object]) -> dict[str, object]:
        self.link_ids.append(int(record["link_id"]))
        self.last_text = (
            record.get("combined_context")
            or record.get("combined_text")
            or record.get("clean_main_text")
            or record.get("text_content")
        )
        return {
            "task_type": "code automation",
            "tools_used": ["Claude Code", "GitHub"],
            "workflow_summary": "Automates code changes with agent tooling.",
            "workflow_steps": ["Open repo", "Run agent", "Review diff"],
            "tags": ["coding", "agents", "automation"],
        }


class WorkflowExtractionTests(unittest.TestCase):
    def test_extracts_workflows_from_sqlite_with_limit_and_platform(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            output_path = root / "exports" / "workflows.jsonl"
            _seed_workflow_db(db_path)
            extractor = FakeWorkflowExtractor()

            result = extract_workflows(
                db_path=db_path,
                output_path=output_path,
                limit=1,
                platform="github",
                extractor=extractor,
            )

            self.assertEqual(result.records_read, 1)
            self.assertEqual(result.workflows_exported, 1)
            self.assertEqual(extractor.link_ids, [1])
            self.assertEqual(extractor.last_text, "Combined workflow context.")
            records = [
                json.loads(line)
                for line in output_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(records[0]["link_id"], 1)
            self.assertEqual(records[0]["source_url"], "https://github.com/owner/repo")
            self.assertEqual(records[0]["task_type"], "code automation")
            self.assertEqual(records[0]["tools_used"], ["Claude Code", "GitHub"])
            self.assertEqual(records[0]["tags"], ["coding", "agents", "automation"])

    def test_extracts_workflows_from_exported_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            input_jsonl = root / "links.jsonl"
            output_path = root / "workflows.jsonl"
            input_jsonl.write_text(
                json.dumps(
                    {
                        "link_id": 9,
                        "original_url": "https://x.com/user/status/123",
                        "final_url": "https://twitter.com/user/status/123",
                        "platform": "x",
                        "text_content": "Use agents to research a topic.",
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            result = extract_workflows(
                db_path=root / "unused.sqlite3",
                input_jsonl=input_jsonl,
                output_path=output_path,
                extractor=FakeWorkflowExtractor(),
            )

            self.assertEqual(result.workflows_exported, 1)
            record = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(record["link_id"], 9)
            self.assertEqual(record["source_url"], "https://twitter.com/user/status/123")

    def test_loads_openai_config_from_environment(self) -> None:
        config = load_workflow_config(
            {
                "WORKFLOW_LLM_PROVIDER": "openai",
                "WORKFLOW_LLM_MODEL": "test-model",
                "OPENAI_API_KEY": "test-key",
                "OPENAI_RESPONSES_URL": "https://api.example.test/v1/responses",
            }
        )

        self.assertEqual(config.provider, "openai")
        self.assertEqual(config.model, "test-model")
        self.assertEqual(config.api_key, "test-key")
        self.assertEqual(config.responses_url, "https://api.example.test/v1/responses")

    def test_rejects_missing_openai_key(self) -> None:
        with self.assertRaises(ValueError):
            build_workflow_extractor(
                WorkflowExtractionConfig(
                    provider="openai",
                    model="test-model",
                    api_key=None,
                    responses_url="https://api.example.test/v1/responses",
                )
            )

    def test_extracts_top_workflows_and_skips_existing_without_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_top_workflow_db(db_path)
            extractor = FakeWorkflowExtractor()

            first = extract_top_workflows(
                db_path=db_path,
                category="memory_context",
                limit=5,
                min_score=0.6,
                extractor=extractor,
            )
            second = extract_top_workflows(
                db_path=db_path,
                category="memory_context",
                limit=5,
                min_score=0.6,
                extractor=extractor,
            )

            self.assertEqual(first.documents_selected, 1)
            self.assertEqual(first.workflows_created, 1)
            self.assertEqual(second.documents_selected, 0)
            self.assertEqual(second.workflows_created, 0)

    def test_extract_top_workflows_refresh_updates_existing_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_top_workflow_db(db_path)
            extractor = FakeWorkflowExtractor()

            extract_top_workflows(
                db_path=db_path,
                category="memory_context",
                limit=5,
                min_score=0.6,
                extractor=extractor,
            )
            refreshed = extract_top_workflows(
                db_path=db_path,
                category="memory_context",
                limit=5,
                min_score=0.6,
                refresh=True,
                extractor=extractor,
            )

            self.assertEqual(refreshed.documents_selected, 1)
            self.assertEqual(refreshed.workflows_created, 0)

    def test_inspect_workflows_formats_summary_steps_and_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_top_workflow_db(db_path)
            extract_top_workflows(
                db_path=db_path,
                category="memory_context",
                limit=5,
                min_score=0.6,
                extractor=FakeWorkflowExtractor(),
            )

            output = format_workflows(inspect_workflows(db_path, limit=5))

            self.assertIn("workflow_summary: Automates code changes", output)
            self.assertIn("workflow_steps: Open repo, Run agent, Review diff", output)
            self.assertIn("tools_used: Claude Code, GitHub", output)


def _seed_workflow_db(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES
            (1, 'https://github.com/owner/repo', 'https://github.com/owner/repo', 'github', 'github.com'),
            (2, 'https://x.com/user/status/123', 'https://x.com/user/status/123', 'x', 'x.com')
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                link_id, final_url, title, main_text, clean_main_text, combined_text,
                combined_context,
                raw_html_path, status_code,
                fetch_status, fetched_at
            )
            VALUES
            (1, 'https://github.com/owner/repo', 'Repo title',
             'Claude Code agent workflow for implementing features.',
             'Clean workflow text.',
             'Combined workflow text.',
             'Combined workflow context.',
             'data/cache/repo.html', 200, 'success', '2026-04-12 01:00:00'),
            (2, 'https://twitter.com/user/status/123', NULL,
             'Research automation workflow with AI agents.',
             'Clean research workflow.',
             'Combined research workflow.',
             'Combined research workflow context.',
             'data/cache/x-post-123.json', 200, 'success', '2026-04-12 02:00:00')
            """
        )


def _seed_top_workflow_db(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, doc_type, platform, url, title, text_content, quality_status
            )
            VALUES (
                1, 'github_readme', 'github', 'https://github.com/org/memory',
                'Memory workflow repo',
                'Persistent memory context workflow for coding agents with setup steps.',
                'ok'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO categories (id, name, description)
            VALUES (1, 'memory_context', 'Memory context')
            """
        )
        conn.execute(
            """
            INSERT INTO document_categories (
                document_id, category_id, confidence, is_primary
            )
            VALUES (1, 1, 0.9, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO tags (id, name, description)
            VALUES (1, 'memory', 'Memory')
            """
        )
        conn.execute(
            """
            INSERT INTO document_tags (document_id, tag_id, confidence)
            VALUES (1, 1, 0.9)
            """
        )
        conn.execute(
            """
            INSERT INTO document_scores (
                document_id, popularity_score, feature_score, community_score,
                freshness_score, workflow_relevance_score, overall_score, score_notes
            )
            VALUES (1, 0.8, 0.8, 0.6, 0.7, 0.9, 0.82, 'strong workflow candidate')
            """
        )


if __name__ == "__main__":
    unittest.main()
