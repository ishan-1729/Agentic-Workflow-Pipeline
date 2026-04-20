from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.candidate_groups import (
    format_candidate_groups,
    format_promotion_candidates,
    format_promotion_result,
    format_ranking_gaps,
    format_unscored_candidates,
    inspect_candidate_groups,
    inspect_promotion_candidates,
    inspect_unscored_candidates,
    promote_ranking_candidates,
    ranking_gaps,
)
from ai_link_ingestor.db import init_db


class CandidateGroupTests(unittest.TestCase):
    def test_inspect_candidate_groups_merges_linked_and_duplicate_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_candidate_docs(db_path)

            groups = inspect_candidate_groups(
                db_path,
                category="agent_orchestration",
                limit=10,
            )
            output = format_candidate_groups(groups)

            self.assertIn("grouped_document_ids: 1, 2", output)
            self.assertIn("tweet plus linked artifact", output)
            self.assertIn("score_coverage: 1/2", output)
            self.assertIn("unscored_document_ids: 1", output)

            skill_groups = inspect_candidate_groups(
                db_path,
                category="skills_extensions",
                limit=10,
            )
            skill_output = format_candidate_groups(skill_groups)

            self.assertIn("grouped_document_ids: 3, 4", skill_output)
            self.assertIn("duplicate canonical URL docs 3, 4", skill_output)
            self.assertIn("wrapper/no-JS docs 5", skill_output)

    def test_ranking_gaps_flags_readiness_problems_and_secondary_promotions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_candidate_docs(db_path)

            output = format_ranking_gaps(ranking_gaps(db_path, limit=10))

            self.assertIn("category: agent_orchestration", output)
            self.assertIn("low average confidence", output)
            self.assertIn("many unscored candidates", output)
            self.assertIn("strong_secondary_document_ids: 7", output)
            self.assertIn("category: skills_extensions", output)
            self.assertIn("duplicate or wrapper artifacts", output)

    def test_inspect_promotion_candidates_prefers_durable_secondary_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_candidate_docs(db_path)

            output = format_promotion_candidates(
                inspect_promotion_candidates(
                    db_path,
                    category="skills_extensions",
                    limit=10,
                )
            )

            self.assertIn("category: skills_extensions", output)
            self.assertIn("current_primary_docs: 5, 6", output)
            self.assertIn("promotable_secondary_docs: 8", output)
            self.assertIn("linked durable artifact in candidate group", output)

    def test_promote_ranking_candidates_scores_promotable_documents_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_candidate_docs(db_path)

            first = promote_ranking_candidates(
                db_path,
                category="skills_extensions",
                limit=10,
            )
            second = promote_ranking_candidates(
                db_path,
                category="skills_extensions",
                limit=10,
            )
            output = format_promotion_result(second)

            self.assertIn(8, first.candidate_document_ids)
            self.assertEqual(first.scores_added, 1)
            self.assertEqual(second.scores_added, 0)
            self.assertIn("Category assignments changed: 0", output)

    def test_inspect_unscored_candidates_shows_partial_score_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_candidate_docs(db_path)

            output = format_unscored_candidates(
                inspect_unscored_candidates(
                    db_path,
                    category="skills_extensions",
                    limit=10,
                )
            )

            self.assertIn("score_coverage: 0/3", output)
            self.assertIn("unscored_document_ids: 5, 6, 8", output)
            self.assertIn("unscored_durable_document_ids: 8", output)


def _seed_candidate_docs(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.executescript(
            """
            INSERT INTO categories (id, name, description)
            VALUES
                (1, 'agent_orchestration', 'Agent coordination'),
                (2, 'skills_extensions', 'Skills and extensions'),
                (3, 'code_understanding', 'Code understanding');

            INSERT INTO documents (
                id, doc_type, platform, url, canonical_url, title, text_content, quality_status
            )
            VALUES
                (
                    1, 'tweet', 'x', 'https://twitter.com/user/status/1',
                    'https://twitter.com/user/status/1', NULL,
                    'Launch thread linking to a new multi-agent orchestration repo.',
                    'ok'
                ),
                (
                    2, 'github_readme', 'github', 'https://github.com/acme/orchestrator',
                    'https://github.com/acme/orchestrator', 'Agent Orchestrator',
                    'README with installation usage workflow examples. 2k stars.',
                    'ok'
                ),
                (
                    3, 'web_page', 'web', 'https://docs.example.com/skills',
                    'https://docs.example.com/skills', 'Skill docs',
                    'Reusable agent skills with commands and examples.',
                    'ok'
                ),
                (
                    4, 'linked_web_page', 'web', 'https://docs.example.com/skills/',
                    'https://docs.example.com/skills', 'Skill docs duplicate',
                    'Reusable agent skills with commands and examples.',
                    'ok'
                ),
                (
                    5, 'linked_tweet', 'x', 'https://x.com/i/article/5',
                    'https://x.com/i/article/5', NULL,
                    'JavaScript is not available. Please enable JavaScript or switch to a supported browser.',
                    'ok'
                ),
                (
                    6, 'tweet', 'x', 'https://twitter.com/user/status/6',
                    'https://twitter.com/user/status/6', NULL,
                    'A tweet linking to a wrapped skill article.',
                    'ok'
                ),
                (
                    7, 'web_page', 'web', 'https://example.com/orchestration-patterns',
                    'https://example.com/orchestration-patterns', 'Orchestration patterns',
                    'A deep guide to multi-agent orchestration and planning.',
                    'ok'
                ),
                (
                    8, 'github_readme', 'github', 'https://github.com/acme/skill-pack',
                    'https://github.com/acme/skill-pack', 'Skill pack repo',
                    'Reusable agent skill pack with installation, usage, commands, and examples.',
                    'ok'
                );

            INSERT INTO document_relations (
                from_document_id, to_document_id, relation_type, anchor_url
            )
            VALUES
                (1, 2, 'links_to', 'https://github.com/acme/orchestrator'),
                (6, 8, 'links_to', 'https://github.com/acme/skill-pack');

            UPDATE documents SET parent_document_id = 6 WHERE id = 5;

            INSERT INTO document_categories (
                document_id, category_id, confidence, is_primary
            )
            VALUES
                (1, 1, 0.55, 1),
                (2, 1, 0.95, 1),
                (3, 2, 0.90, 1),
                (4, 2, 0.88, 1),
                (5, 2, 0.45, 1),
                (6, 2, 0.50, 1),
                (7, 3, 0.90, 1),
                (7, 1, 0.75, 0),
                (8, 3, 0.80, 1);

            INSERT INTO document_scores (
                document_id, popularity_score, feature_score, community_score,
                freshness_score, workflow_relevance_score, overall_score, score_notes
            )
            VALUES
                (2, 0.70, 0.70, 0.60, 0.70, 0.80, 0.72, 'strong repo'),
                (3, 0.40, 0.70, 0.40, 0.45, 0.70, 0.55, 'skill docs'),
                (7, 0.40, 0.80, 0.40, 0.45, 0.80, 0.62, 'secondary fit');
            """
        )


if __name__ == "__main__":
    unittest.main()
