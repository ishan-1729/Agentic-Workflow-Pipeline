from __future__ import annotations

import unittest

from ai_link_ingestor.linked_content import extract_urls


class LinkedContentTests(unittest.TestCase):
    def test_trims_glued_text_from_tco_urls(self) -> None:
        self.assertEqual(
            extract_urls("Guide: https://t.co/i0R8puqJ6kReference: more"),
            ["https://t.co/i0R8puqJ6k"],
        )


if __name__ == "__main__":
    unittest.main()
