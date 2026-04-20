from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.db import init_db
from ai_link_ingestor.github_quality import (
    format_github_quality_summary,
    github_quality_summary,
    list_clean_github_rows,
    list_noisy_github_rows,
)


class GitHubQualityTests(unittest.TestCase):
    def test_lists_noisy_and_clean_github_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_quality_db(db_path)

            noisy = list_noisy_github_rows(db_path, limit=10)
            clean = list_clean_github_rows(db_path, limit=10)

            self.assertEqual([row.link_id for row in noisy], [1])
            self.assertIn("pull requests", noisy[0].raw_noise_terms)
            self.assertEqual([row.link_id for row in clean], [2])
            self.assertIn("Meaningful README content", clean[0].clean_preview)

    def test_formats_github_quality_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "links.sqlite3"
            _seed_quality_db(db_path)

            summary = github_quality_summary(db_path)
            output = format_github_quality_summary(summary)

            self.assertEqual(summary.total_github, 2)
            self.assertEqual(summary.fetched_github, 2)
            self.assertEqual(summary.clean_text_present, 1)
            self.assertEqual(summary.noisy_raw_rows, 1)
            self.assertIn("total github links: 2", output)


def _seed_quality_db(db_path: Path) -> None:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """
            INSERT INTO links (id, raw_url, normalized_url, platform, domain)
            VALUES
            (1, 'https://github.com/noisy/repo', 'https://github.com/noisy/repo', 'github', 'github.com'),
            (2, 'https://github.com/clean/repo', 'https://github.com/clean/repo', 'github', 'github.com')
            """
        )
        conn.execute(
            """
            INSERT INTO link_fetches (
                link_id, final_url, main_text, clean_main_text, raw_html_path,
                status_code, fetch_status, repo_owner, repo_name
            )
            VALUES
            (1, 'https://github.com/noisy/repo',
             'Notifications Fork Star Issues Pull requests Actions Projects Security and quality',
             '', 'data/cache/noisy.html', 200, 'success', 'noisy', 'repo'),
            (2, 'https://github.com/clean/repo',
             'Meaningful README content with installation usage examples, feature details, architecture notes, and automation guidance.',
             'Meaningful README content with installation usage examples, feature details, architecture notes, and automation guidance.',
             'data/cache/clean.html', 200, 'success', 'clean', 'repo')
            """
        )


if __name__ == "__main__":
    unittest.main()
