from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ai_link_ingestor.x_fetcher import (
    XFetchConfig,
    fetch_x_post,
    load_x_fetch_config,
    parse_x_post_id,
)


class XFetcherTests(unittest.TestCase):
    def test_extracts_post_ids_from_x_and_twitter_urls(self) -> None:
        cases = {
            "https://x.com/user/status/1234567890": "1234567890",
            "https://twitter.com/user/statuses/1234567890?s=20": "1234567890",
            "https://x.com/i/status/1234567890": "1234567890",
            "https://example.com/user/status/1234567890": None,
            "https://x.com/user": None,
        }

        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(parse_x_post_id(url), expected)

    def test_loads_api_config_from_environment(self) -> None:
        config = load_x_fetch_config(
            {
                "X_FETCH_METHOD": "api",
                "X_BEARER_TOKEN": "token",
                "X_API_BASE_URL": "https://api.example.test/2/tweets/",
            }
        )

        self.assertEqual(config.method, "api")
        self.assertEqual(config.bearer_token, "token")
        self.assertEqual(config.api_base_url, "https://api.example.test/2/tweets")

    def test_oembed_fallback_extracts_text_and_author(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            requested_urls: list[str] = []

            def fake_request_json(
                url: str,
                headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                requested_urls.append(url)
                self.assertEqual(headers, {})
                return (
                    200,
                    json.dumps(
                        {
                            "url": "https://twitter.com/user/status/123",
                            "author_name": "Example User",
                            "html": (
                                "<blockquote><p>Hello from X</p>"
                                "<a href='https://twitter.com/user/status/123'>date</a>"
                                "</blockquote>"
                            ),
                        }
                    ).encode("utf-8"),
                )

            content, raw_path = fetch_x_post(
                url="https://x.com/user/status/123",
                cache_dir=Path(tmpdir),
                timeout=10,
                retries=0,
                retry_delay=0,
                config=XFetchConfig(
                    method="oembed",
                    bearer_token=None,
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                request_json=fake_request_json,
            )

            self.assertTrue(requested_urls[0].startswith("https://publish.example.test/oembed?"))
            self.assertEqual(content.post_id, "123")
            self.assertEqual(content.text, "Hello from X")
            self.assertEqual(content.author, "Example User")
            self.assertEqual(content.final_url, "https://twitter.com/user/status/123")
            self.assertIsNone(content.quoted_post_id)
            self.assertIsNone(content.quoted_text)
            self.assertTrue(raw_path.exists())

    def test_api_extracts_quoted_tweet(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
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
                                "id": "123",
                                "text": "Main post text",
                                "author_id": "u1",
                                "created_at": "2026-04-15T00:00:00Z",
                                "referenced_tweets": [
                                    {"type": "quoted", "id": "456"}
                                ],
                            },
                            "includes": {
                                "users": [
                                    {"id": "u1", "username": "main_author"},
                                    {"id": "u2", "username": "quoted_author"},
                                ],
                                "tweets": [
                                    {
                                        "id": "456",
                                        "text": "Quoted post text",
                                        "author_id": "u2",
                                        "created_at": "2026-04-14T00:00:00Z",
                                    }
                                ],
                            },
                        }
                    ).encode("utf-8"),
                )

            content, _raw_path = fetch_x_post(
                url="https://x.com/user/status/123",
                cache_dir=Path(tmpdir),
                timeout=10,
                retries=0,
                retry_delay=0,
                config=XFetchConfig(
                    method="api",
                    bearer_token="token",
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                request_json=fake_request_json,
            )

            self.assertEqual(content.quoted_post_id, "456")
            self.assertEqual(content.quoted_text, "Quoted post text")
            self.assertEqual(content.quoted_author, "quoted_author")
            self.assertEqual(content.quoted_created_at, "2026-04-14T00:00:00Z")

    def test_oembed_extracts_nested_quoted_tweet_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            def fake_request_json(
                _url: str,
                _headers: dict[str, str],
                _timeout: int,
            ) -> tuple[int, bytes]:
                return (
                    200,
                    json.dumps(
                        {
                            "url": "https://twitter.com/main/status/123",
                            "author_name": "Main Author",
                            "html": (
                                "<blockquote>"
                                "<p>Main text</p>"
                                "<blockquote>"
                                "<p>Quoted text</p>"
                                "<a href='https://twitter.com/quoted/status/456'>date</a>"
                                "</blockquote>"
                                "<a href='https://twitter.com/main/status/123'>date</a>"
                                "</blockquote>"
                            ),
                        }
                    ).encode("utf-8"),
                )

            content, _raw_path = fetch_x_post(
                url="https://x.com/main/status/123",
                cache_dir=Path(tmpdir),
                timeout=10,
                retries=0,
                retry_delay=0,
                config=XFetchConfig(
                    method="oembed",
                    bearer_token=None,
                    api_base_url="https://api.example.test/2/tweets",
                    oembed_url="https://publish.example.test/oembed",
                ),
                request_json=fake_request_json,
            )

            self.assertEqual(content.text, "Main text")
            self.assertEqual(content.quoted_post_id, "456")
            self.assertEqual(content.quoted_text, "Quoted text date")
            self.assertEqual(content.quoted_author, "quoted")


if __name__ == "__main__":
    unittest.main()
