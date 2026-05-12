import unittest

from bs4 import BeautifulSoup

from x_agent.pages import extract_tweet_content, render_tweet_content_html


def _normalize_whitespace(text: str) -> str:
    normalized = (text or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return " ".join(normalized.split())


class PagesTest(unittest.TestCase):
    def test_extract_tweet_content_preserves_link_and_alt_text(self) -> None:
        root = BeautifulSoup(
            '<div>Hello <a href="/alice/status/1">world</a><img alt=" :) " /></div>',
            "html.parser",
        ).find("div")

        content, content_html = extract_tweet_content(root, normalize_whitespace=_normalize_whitespace)

        self.assertEqual(content, "Hello world :)")
        self.assertIn('href="https://x.com/alice/status/1"', content_html)
        self.assertIn("world", content_html)

    def test_render_tweet_content_html_truncates_with_ellipsis(self) -> None:
        html_fragment = render_tweet_content_html(
            [{"type": "text", "text": "abcdef"}],
            max_chars=4,
        )

        self.assertEqual(html_fragment, "abcd…")


if __name__ == '__main__':
    unittest.main()