from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ai_link_ingestor.importer import import_links


class ImportLinksTests(unittest.TestCase):
    def test_imports_normalized_unique_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            input_path = root / "input.jsonl"
            db_path = root / "links.sqlite3"
            rows = [
                {"url": "https://example.com/path/?utm_source=chat&a=1"},
                {"url": "https://EXAMPLE.com/path?a=1#fragment"},
                {"url": "https://github.com/openai/openai-python"},
                {"url": "not a url"},
                {"url": 123},
            ]
            input_path.write_text(
                "\n".join(json.dumps(row) for row in rows) + "\n",
                encoding="utf-8",
            )

            summary = import_links(input_path=input_path, db_path=db_path)

            self.assertEqual(summary.rows_read, 5)
            self.assertEqual(summary.inserted, 2)
            self.assertEqual(summary.duplicates, 1)
            self.assertEqual(summary.invalid, 2)

            with closing(sqlite3.connect(db_path)) as conn:
                db_rows = conn.execute(
                    "SELECT normalized_url, platform, domain FROM links ORDER BY normalized_url"
                ).fetchall()

            self.assertEqual(
                db_rows,
                [
                    ("https://example.com/path?a=1", "web", "example.com"),
                    (
                        "https://github.com/openai/openai-python",
                        "github",
                        "github.com",
                    ),
                ],
            )


if __name__ == "__main__":
    unittest.main()
