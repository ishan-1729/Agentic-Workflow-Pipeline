from __future__ import annotations

import unittest
from urllib.parse import urljoin

from ai_link_ingestor.github_fetcher import (
    clean_github_text,
    extract_github_repository_content,
)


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


class NoisyGitHubPage:
    status = 200
    url = "https://github.com/example/repo"
    body = b"<html>raw github html</html>"

    def css(self, selector: str) -> FakeSelectors:
        values = {
            "title::text": FakeSelectors(["GitHub - example/repo: Useful repo · GitHub"]),
            "meta[name='octolytics-dimension-repository_nwo']::attr(content)": FakeSelectors(
                ["example/repo"]
            ),
            "meta[name='description']::attr(content)": FakeSelectors(
                ["Useful repo - example/repo"]
            ),
            "meta[property='og:description']::attr(content)": FakeSelectors([]),
            "meta[property='og:image']::attr(content)": FakeSelectors([]),
            "meta[name='twitter:image']::attr(content)": FakeSelectors([]),
            "article.markdown-body": FakeSelectors(
                [
                    FakeElement(
                        "\n".join(
                            [
                                "Notifications",
                                "Fork",
                                "Star",
                                "Issues",
                                "Pull requests",
                                "Actions",
                                "Projects",
                                "Security and quality",
                                "Insights",
                                "Additional navigation options",
                                "# Usage",
                                "Run the agent to automate repository maintenance.",
                            ]
                        )
                    )
                ]
            ),
            ".markdown-body": FakeSelectors([]),
            "[itemprop='text']": FakeSelectors([]),
            "main": FakeSelectors([FakeElement("Notifications Fork Star raw page text")]),
            "body": FakeSelectors([]),
            "script[type='application/json'][data-target='react-app.embeddedData']::text": FakeSelectors(
                []
            ),
            "a[aria-label$=', (File)']::attr(title)": FakeSelectors([]),
            "a[aria-label$=', (Directory)']::attr(title)": FakeSelectors([]),
        }
        return values.get(selector, FakeSelectors([]))

    def xpath(self, selector: str) -> FakeSelectors:
        if "canonical" in selector:
            return FakeSelectors(["https://github.com/example/repo"])
        return FakeSelectors([])

    def get_all_text(self, **_: object) -> str:
        return "fallback"

    def urljoin(self, relative_url: str) -> str:
        return urljoin(self.url, relative_url)


class GitHubFetcherTests(unittest.TestCase):
    def test_clean_github_text_strips_common_ui_noise(self) -> None:
        cleaned = clean_github_text(
            "\n".join(
                [
                    "Notifications",
                    "Fork",
                    "Star",
                    "Pull requests",
                    "Branches",
                    "Tags",
                    "Meaningful installation instructions",
                ]
            )
        )

        self.assertEqual(cleaned, "Meaningful installation instructions")

    def test_extract_github_repository_content_keeps_clean_readme(self) -> None:
        content = extract_github_repository_content(
            NoisyGitHubPage(),
            requested_url="https://github.com/example/repo",
        )

        self.assertEqual(content.repo_owner, "example")
        self.assertEqual(content.repo_name, "repo")
        self.assertEqual(content.repo_description, "Useful repo")
        self.assertEqual(content.main_text, content.clean_main_text)
        self.assertIn("Repository description:\nUseful repo", content.clean_main_text)
        self.assertIn("# Usage", content.clean_main_text)
        self.assertIn("Run the agent", content.clean_main_text)
        self.assertNotIn("Notifications", content.clean_main_text)
        self.assertNotIn("Pull requests", content.clean_main_text)


if __name__ == "__main__":
    unittest.main()
