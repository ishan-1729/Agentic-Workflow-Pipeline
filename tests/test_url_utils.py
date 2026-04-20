from __future__ import annotations

import unittest

from ai_link_ingestor.url_utils import detect_platform, normalize_url


class NormalizeUrlTests(unittest.TestCase):
    def test_normalizes_host_scheme_query_and_fragment(self) -> None:
        url = normalize_url(
            "HTTPS://Example.COM:443/path/?b=2&utm_source=chat&a=1#section"
        )

        self.assertEqual(url, "https://example.com/path?a=1&b=2")

    def test_adds_https_when_scheme_is_missing(self) -> None:
        self.assertEqual(normalize_url("github.com/org/repo"), "https://github.com/org/repo")

    def test_rejects_non_http_urls(self) -> None:
        with self.assertRaises(ValueError):
            normalize_url("mailto:test@example.com")


class DetectPlatformTests(unittest.TestCase):
    def test_detects_known_platforms(self) -> None:
        cases = {
            "https://x.com/i/status/1": "x",
            "https://github.com/openai/openai-python": "github",
            "https://youtu.be/example": "youtube",
            "https://arxiv.org/abs/1706.03762": "arxiv",
            "https://openai.com/research": "openai",
            "https://anthropic.com/news": "anthropic",
            "https://example.com/report.pdf": "pdf",
            "https://example.com/page": "web",
        }

        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(detect_platform(url), expected)


if __name__ == "__main__":
    unittest.main()
