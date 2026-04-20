from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import urljoin

from ai_link_ingestor.db import init_db
from ai_link_ingestor.fetcher import fetch_non_x_links
from ai_link_ingestor.x_fetcher import XFetchConfig


class FakeSelectors(list):
    def get(self) -> str | None:
        return self[0] if self else None

    def getall(self) -> list[str]:
        return list(self)


class FakeElement:
    def __init__(self, text: str) -> None:
        self._text = text

    def get_all_text(self, **_: object) -> str:
        return self._text


class FakePage:
    status = 200
    url = "https://example.com/final"
    body = b"<html><body>cached</body></html>"

    def css(self, selector: str) -> FakeSelectors:
        values = {
            "title::text": FakeSelectors([" Example title "]),
            "main": FakeSelectors([FakeElement("Main   text\n\nwith spacing")]),
            "article": FakeSelectors([]),
            "[role='main']": FakeSelectors([]),
            "body": FakeSelectors([]),
            "img::attr(src)": FakeSelectors(["/image.png", "data:image/png;base64,abc"]),
            "img::attr(data-src)": FakeSelectors([]),
            "meta[property='og:image']::attr(content)": FakeSelectors(
                ["https://cdn.example.com/og.png"]
            ),
            "meta[name='twitter:image']::attr(content)": FakeSelectors([]),
            "source::attr(srcset)": FakeSelectors(["/small.jpg 1x, /large.jpg 2x"]),
        }
        return values.get(selector, FakeSelectors([]))

    def xpath(self, selector: str) -> FakeSelectors:
        if "canonical" in selector:
            return FakeSelectors(["/canonical"])
        return FakeSelectors([])

    def get_all_text(self, **_: object) -> str:
        return "fallback text"

    def urljoin(self, relative_url: str) -> str:
        return urljoin(self.url, relative_url)


class FakeGitHubPage:
    status = 200
    url = "https://github.com/example-owner/example-repo"
    body = b"<html><body>github repo</body></html>"

    def css(self, selector: str) -> FakeSelectors:
        values = {
            "title::text": FakeSelectors(
                ["GitHub - example-owner/example-repo: Clean repository description · GitHub"]
            ),
            "meta[name='octolytics-dimension-repository_nwo']::attr(content)": FakeSelectors(
                ["example-owner/example-repo"]
            ),
            "meta[name='description']::attr(content)": FakeSelectors(
                ["Clean repository description - example-owner/example-repo"]
            ),
            "meta[property='og:description']::attr(content)": FakeSelectors([]),
            "meta[property='og:image']::attr(content)": FakeSelectors(
                ["https://opengraph.githubassets.com/example"]
            ),
            "meta[name='twitter:image']::attr(content)": FakeSelectors([]),
            "article.markdown-body": FakeSelectors(
                [
                    FakeElement(
                        "# README\n\nNotifications\nFork\nStar\nIssues\n"
                        "Useful   repository text\nPull requests\n"
                        "Installation\nRun the tool."
                    )
                ]
            ),
            ".markdown-body": FakeSelectors([]),
            "[itemprop='text']": FakeSelectors([]),
            "script[type='application/json'][data-target='react-app.embeddedData']::text": FakeSelectors(
                []
            ),
            "a[aria-label$=', (File)']::attr(title)": FakeSelectors([]),
            "a[aria-label$=', (Directory)']::attr(title)": FakeSelectors([]),
        }
        return values.get(selector, FakeSelectors([]))

    def xpath(self, selector: str) -> FakeSelectors:
        if "canonical" in selector:
            return FakeSelectors(["https://github.com/example-owner/example-repo"])
        return FakeSelectors([])

    def get_all_text(self, **_: object) -> str:
        return "generic fallback text"

    def urljoin(self, relative_url: str) -> str:
        return urljoin(self.url, relative_url)


class FakeGitHubFallbackPage(FakePage):
    url = "https://github.com/example-owner/example-repo"
    body = b"<html><body>fallback</body></html>"


class FetcherTests(unittest.TestCase):
    def test_fetches_only_non_x_links_and_stores_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            cache_dir = root / "cache"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES
                    ('https://x.com/i/status/1', 'https://x.com/i/status/1', 'x', 'x.com'),
                    ('https://example.com/page', 'https://example.com/page', 'web', 'example.com')
                    """
                )

            requested_urls: list[str] = []

            def fake_fetch(url: str, **_: object) -> FakePage:
                requested_urls.append(url)
                return FakePage()

            summary = fetch_non_x_links(
                db_path=db_path,
                cache_dir=cache_dir,
                platform="web",
                fetch_page=fake_fetch,
            )

            self.assertEqual(requested_urls, ["https://example.com/page"])
            self.assertEqual(summary.selected, 1)
            self.assertEqual(summary.succeeded, 1)
            self.assertEqual(summary.failed, 0)

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT final_url, canonical_url, title, main_text, image_urls_json,
                           raw_html_path, fetch_status, attempt_count
                    FROM link_fetches
                    """
                ).fetchone()

            self.assertEqual(row[0], "https://example.com/final")
            self.assertEqual(row[1], "https://example.com/canonical")
            self.assertEqual(row[2], "Example title")
            self.assertEqual(row[3], "Main text\nwith spacing")
            self.assertEqual(
                json.loads(row[4]),
                [
                    "https://example.com/image.png",
                    "https://cdn.example.com/og.png",
                    "https://example.com/small.jpg",
                    "https://example.com/large.jpg",
                ],
            )
            self.assertEqual(row[6], "success")
            self.assertEqual(row[7], 1)
            self.assertTrue(Path(row[5]).exists())

    def test_x_fetch_extracts_single_linked_github_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES (
                        'https://x.com/example/status/12345',
                        'https://x.com/example/status/12345',
                        'x',
                        'x.com'
                    )
                    """
                )

            def fake_request_json(
                _url: str,
                _headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                return (
                    200,
                    json.dumps(
                        {
                            "data": {
                                "id": "12345",
                                "text": "Read this https://t.co/repo",
                                "author_id": "u1",
                            },
                            "includes": {
                                "users": [{"id": "u1", "username": "example"}],
                            },
                        }
                    ).encode("utf-8"),
                )

            fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="x",
                x_config=XFetchConfig(
                    method="api",
                    bearer_token="test-token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                x_request_json=fake_request_json,
                expand_url=lambda _url, _timeout: "https://github.com/example-owner/example-repo",
                fetch_page=lambda *_args, **_kwargs: FakeGitHubPage(),
            )

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT extracted_links_json, linked_contents_json, combined_context
                    FROM link_fetches
                    """
                ).fetchone()

            self.assertEqual(
                json.loads(row[0]),
                ["https://github.com/example-owner/example-repo"],
            )
            linked = json.loads(row[1])
            self.assertEqual(linked[0]["platform"], "github")
            self.assertIn("Useful repository text", linked[0]["extracted_text"])
            self.assertIn("Linked content:", row[2])
            self.assertIn("https://github.com/example-owner/example-repo", row[2])

    def test_x_fetch_extracts_multiple_links_with_deduplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES (
                        'https://x.com/example/status/12345',
                        'https://x.com/example/status/12345',
                        'x',
                        'x.com'
                    )
                    """
                )

            def fake_request_json(
                _url: str,
                _headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                return (
                    200,
                    json.dumps(
                        {
                            "data": {
                                "id": "12345",
                                "text": "Links https://t.co/a https://example.com/post https://t.co/a",
                                "author_id": "u1",
                            },
                            "includes": {
                                "users": [{"id": "u1", "username": "example"}],
                            },
                        }
                    ).encode("utf-8"),
                )

            def expand(url: str, _timeout: int) -> str:
                if url == "https://t.co/a":
                    return "https://github.com/example-owner/example-repo"
                return url

            fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="x",
                x_config=XFetchConfig(
                    method="api",
                    bearer_token="test-token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                x_request_json=fake_request_json,
                expand_url=expand,
                fetch_page=lambda url, **_kwargs: FakeGitHubPage()
                if "github.com" in url
                else FakePage(),
            )

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    "SELECT extracted_links_json, linked_contents_json FROM link_fetches"
                ).fetchone()

            self.assertEqual(
                json.loads(row[0]),
                ["https://github.com/example-owner/example-repo", "https://example.com/post"],
            )
            self.assertEqual(len(json.loads(row[1])), 2)

    def test_x_linked_content_skips_http_error_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES (
                        'https://x.com/example/status/12345',
                        'https://x.com/example/status/12345',
                        'x',
                        'x.com'
                    )
                    """
                )

            class MissingPage(FakePage):
                status = 404

            def fake_request_json(
                _url: str,
                _headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                return (
                    200,
                    json.dumps(
                        {
                            "data": {
                                "id": "12345",
                                "text": "Broken https://example.com/missing",
                                "author_id": "u1",
                            },
                            "includes": {
                                "users": [{"id": "u1", "username": "example"}],
                            },
                        }
                    ).encode("utf-8"),
                )

            fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="x",
                x_config=XFetchConfig(
                    method="api",
                    bearer_token="test-token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                x_request_json=fake_request_json,
                fetch_page=lambda *_args, **_kwargs: MissingPage(),
            )

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    "SELECT linked_contents_json, combined_context FROM link_fetches"
                ).fetchone()

            linked = json.loads(row[0])
            self.assertEqual(linked[0]["error_message"], "HTTP 404")
            self.assertNotIn("Linked content:", row[1])

    def test_x_fetch_combines_quote_and_linked_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES (
                        'https://x.com/example/status/12345',
                        'https://x.com/example/status/12345',
                        'x',
                        'x.com'
                    )
                    """
                )

            def fake_request_json(
                _url: str,
                _headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                return (
                    200,
                    json.dumps(
                        {
                            "data": {
                                "id": "12345",
                                "text": "Main with link https://example.com/post",
                                "author_id": "u1",
                                "referenced_tweets": [{"type": "quoted", "id": "456"}],
                            },
                            "includes": {
                                "users": [
                                    {"id": "u1", "username": "example"},
                                    {"id": "u2", "username": "quoted"},
                                ],
                                "tweets": [
                                    {
                                        "id": "456",
                                        "text": "Quoted text",
                                        "author_id": "u2",
                                    }
                                ],
                            },
                        }
                    ).encode("utf-8"),
                )

            fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="x",
                x_config=XFetchConfig(
                    method="api",
                    bearer_token="test-token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                x_request_json=fake_request_json,
                fetch_page=lambda *_args, **_kwargs: FakePage(),
            )

            with closing(sqlite3.connect(db_path)) as conn:
                context = conn.execute(
                    "SELECT combined_context FROM link_fetches"
                ).fetchone()[0]

            self.assertIn("Main tweet:\nMain with link", context)
            self.assertIn("Quoted tweet:\nQuoted text", context)
            self.assertIn("Linked content:", context)
            self.assertIn("https://example.com/post", context)

    def test_routes_x_links_to_x_fetcher(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES
                    ('https://x.com/example/status/12345',
                     'https://x.com/example/status/12345',
                     'x', 'x.com'),
                    ('https://example.com/page',
                     'https://example.com/page',
                     'web', 'example.com')
                    """
                )

            requested_urls: list[str] = []

            def fake_request_json(
                url: str,
                headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                requested_urls.append(url)
                self.assertEqual(headers["Authorization"], "Bearer test-token")
                return (
                    200,
                    json.dumps(
                        {
                            "data": {
                                "id": "12345",
                                "text": "Post text",
                                "author_id": "u1",
                                "created_at": "2026-04-12T00:00:00.000Z",
                                "referenced_tweets": [
                                    {"type": "quoted", "id": "67890"}
                                ],
                            },
                            "includes": {
                                "users": [
                                    {"id": "u1", "username": "example"},
                                    {"id": "u2", "username": "quoted"},
                                ],
                                "tweets": [
                                    {
                                        "id": "67890",
                                        "text": "Quoted text",
                                        "author_id": "u2",
                                        "created_at": "2026-04-11T00:00:00.000Z",
                                    }
                                ],
                                "media": [
                                    {
                                        "media_key": "m1",
                                        "type": "photo",
                                        "url": "https://pbs.twimg.com/image.jpg",
                                    }
                                ],
                            },
                        }
                    ).encode("utf-8"),
                )

            summary = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="x",
                x_config=XFetchConfig(
                    method="api",
                    bearer_token="test-token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                x_request_json=fake_request_json,
            )

            self.assertEqual(
                requested_urls[0].split("?", 1)[0],
                "https://api.example.test/2/tweets/12345",
            )
            self.assertEqual(summary.selected, 1)
            self.assertEqual(summary.succeeded, 1)
            self.assertEqual(summary.failed, 0)

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT x_post_id, x_original_url, main_text, x_author, x_created_at,
                           x_media_urls_json, final_url, raw_response_path, fetch_status,
                           quoted_post_id, quoted_text, quoted_author, quoted_created_at,
                           combined_text
                    FROM link_fetches
                    """
                ).fetchone()

            self.assertEqual(row[0], "12345")
            self.assertEqual(row[1], "https://x.com/example/status/12345")
            self.assertEqual(row[2], "Post text")
            self.assertEqual(row[3], "example")
            self.assertEqual(row[4], "2026-04-12T00:00:00.000Z")
            self.assertEqual(json.loads(row[5]), ["https://pbs.twimg.com/image.jpg"])
            self.assertEqual(row[6], "https://x.com/i/status/12345")
            self.assertTrue(Path(row[7]).exists())
            self.assertEqual(row[8], "success")
            self.assertEqual(row[9], "67890")
            self.assertEqual(row[10], "Quoted text")
            self.assertEqual(row[11], "quoted")
            self.assertEqual(row[12], "2026-04-11T00:00:00.000Z")
            self.assertEqual(row[13], "Main tweet:\nPost text\n\nQuoted tweet:\nQuoted text")

    def test_x_combined_text_without_quote_is_main_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES (
                        'https://x.com/example/status/12345',
                        'https://x.com/example/status/12345',
                        'x',
                        'x.com'
                    )
                    """
                )

            def fake_request_json(
                _url: str,
                _headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                return (
                    200,
                    json.dumps(
                        {
                            "data": {
                                "id": "12345",
                                "text": "Main only",
                                "author_id": "u1",
                            },
                            "includes": {
                                "users": [{"id": "u1", "username": "example"}],
                            },
                        }
                    ).encode("utf-8"),
                )

            fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="x",
                x_config=XFetchConfig(
                    method="api",
                    bearer_token="test-token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                x_request_json=fake_request_json,
            )

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    "SELECT main_text, quoted_text, combined_text FROM link_fetches"
                ).fetchone()

            self.assertEqual(row[0], "Main only")
            self.assertIsNone(row[1])
            self.assertEqual(row[2], "Main only")

    def test_x_failure_does_not_stop_later_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES
                    ('https://x.com/example/status/12345',
                     'https://x.com/example/status/12345',
                     'x', 'x.com'),
                    ('https://example.com/page',
                     'https://example.com/page',
                     'web', 'example.com')
                    """
                )

            summary = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                retries=0,
                x_request_json=lambda *_args, **_kwargs: (_ for _ in ()).throw(
                    RuntimeError("X failed")
                ),
                fetch_page=lambda *_args, **_kwargs: FakePage(),
            )

            self.assertEqual(summary.selected, 2)
            self.assertEqual(summary.succeeded, 1)
            self.assertEqual(summary.failed, 1)

            with closing(sqlite3.connect(db_path)) as conn:
                statuses = conn.execute(
                    """
                    SELECT links.platform, fetch.fetch_status
                    FROM links
                    JOIN link_fetches AS fetch ON fetch.link_id = links.id
                    ORDER BY links.id
                    """
                ).fetchall()

            self.assertEqual(statuses, [("x", "failed"), ("web", "success")])

    def test_failed_link_does_not_stop_later_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES
                    ('https://bad.example.com', 'https://bad.example.com', 'web', 'bad.example.com'),
                    ('https://example.com/page', 'https://example.com/page', 'web', 'example.com')
                    """
                )

            def fake_fetch(url: str, **_: object) -> FakePage:
                if "bad" in url:
                    raise RuntimeError("network failed")
                return FakePage()

            summary = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                fetch_page=fake_fetch,
            )

            self.assertEqual(summary.selected, 2)
            self.assertEqual(summary.succeeded, 1)
            self.assertEqual(summary.failed, 1)

            with closing(sqlite3.connect(db_path)) as conn:
                statuses = conn.execute(
                    """
                    SELECT links.normalized_url, fetch.fetch_status
                    FROM links
                    JOIN link_fetches AS fetch ON fetch.link_id = links.id
                    ORDER BY links.id
                    """
                ).fetchall()

            self.assertEqual(
                statuses,
                [
                    ("https://bad.example.com", "failed"),
                    ("https://example.com/page", "success"),
                ],
            )

    def test_retry_failed_controls_failed_candidate_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (id, raw_url, normalized_url, platform, domain)
                    VALUES (10, 'https://example.com', 'https://example.com', 'web', 'example.com')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO link_fetches (link_id, fetch_status, error_message, attempt_count)
                    VALUES (10, 'failed', 'previous failure', 1)
                    """
                )

            skipped = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                fetch_page=lambda *_args, **_kwargs: FakePage(),
            )
            retried = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                retry_failed=True,
                fetch_page=lambda *_args, **_kwargs: FakePage(),
            )

            self.assertEqual(skipped.selected, 0)
            self.assertEqual(retried.selected, 1)
            self.assertEqual(retried.succeeded, 1)

    def test_refresh_reprocesses_successful_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (id, raw_url, normalized_url, platform, domain)
                    VALUES (10, 'https://example.com', 'https://example.com', 'web', 'example.com')
                    """
                )
                conn.execute(
                    """
                    INSERT INTO link_fetches (link_id, fetch_status, main_text, attempt_count)
                    VALUES (10, 'success', 'old text', 1)
                    """
                )

            skipped = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="web",
                fetch_page=lambda *_args, **_kwargs: FakePage(),
            )
            refreshed = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="web",
                refresh=True,
                fetch_page=lambda *_args, **_kwargs: FakePage(),
            )

            self.assertEqual(skipped.selected, 0)
            self.assertEqual(refreshed.selected, 1)
            self.assertEqual(refreshed.succeeded, 1)

    def test_routes_github_repository_links_to_github_extractor(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES
                    ('https://github.com/example-owner/example-repo',
                     'https://github.com/example-owner/example-repo',
                     'github', 'github.com'),
                    ('https://example.com/page',
                     'https://example.com/page',
                     'web', 'example.com')
                    """
                )

            requested_urls: list[str] = []

            def fake_fetch(url: str, **_: object) -> FakeGitHubPage:
                requested_urls.append(url)
                return FakeGitHubPage()

            summary = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="github",
                fetch_page=fake_fetch,
            )

            self.assertEqual(
                requested_urls,
                ["https://github.com/example-owner/example-repo"],
            )
            self.assertEqual(summary.succeeded, 1)

            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT repo_owner, repo_name, repo_description, title, main_text,
                           clean_main_text, final_url, raw_html_path
                    FROM link_fetches
                    """
                ).fetchone()

            self.assertEqual(row[0], "example-owner")
            self.assertEqual(row[1], "example-repo")
            self.assertEqual(row[2], "Clean repository description")
            self.assertEqual(
                row[3],
                "GitHub - example-owner/example-repo: Clean repository description",
            )
            self.assertIn("Repository description:", row[4])
            self.assertIn("# README", row[4])
            self.assertNotIn("Notifications", row[4])
            self.assertIn("Repository description:", row[5])
            self.assertIn("# README", row[5])
            self.assertIn("Useful repository text", row[5])
            self.assertIn("Installation", row[5])
            self.assertNotIn("Notifications", row[5])
            self.assertNotIn("Pull requests", row[5])
            self.assertEqual(row[6], "https://github.com/example-owner/example-repo")
            self.assertTrue(Path(row[7]).exists())

    def test_github_extraction_falls_back_to_generic_extractor(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            db_path = root / "links.sqlite3"
            init_db(db_path)
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    INSERT INTO links (raw_url, normalized_url, platform, domain)
                    VALUES (
                        'https://github.com/example-owner/example-repo',
                        'https://github.com/example-owner/example-repo',
                        'github',
                        'github.com'
                    )
                    """
                )

            summary = fetch_non_x_links(
                db_path=db_path,
                cache_dir=root / "cache",
                platform="github",
                fetch_page=lambda *_args, **_kwargs: FakeGitHubFallbackPage(),
            )

            self.assertEqual(summary.succeeded, 1)
            with closing(sqlite3.connect(db_path)) as conn:
                row = conn.execute(
                    """
                    SELECT repo_owner, repo_name, repo_description, title, main_text,
                           clean_main_text
                    FROM link_fetches
                    """
                ).fetchone()

            self.assertIsNone(row[0])
            self.assertIsNone(row[1])
            self.assertIsNone(row[2])
            self.assertEqual(row[3], "Example title")
            self.assertEqual(row[4], "Main text\nwith spacing")
            self.assertEqual(row[5], "Main text\nwith spacing")


if __name__ == "__main__":
    unittest.main()
