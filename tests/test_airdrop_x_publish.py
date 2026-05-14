import unittest

from x_agent.airdrop_x_publish import (
    apply_airdrop_rank_response,
    sanitize_airdrop_watchlist,
    strip_urls_for_x_publish,
)


class AirdropXPublishTest(unittest.TestCase):
    def test_strip_urls(self) -> None:
        s = "see https://x.com/foo/status/1 and https://t.co/abc end"
        out = strip_urls_for_x_publish(s)
        self.assertNotIn("http", out.lower())
        self.assertNotIn("x.com", out.lower())

    def test_sanitize_watchlist(self) -> None:
        items = [{"project": "A", "why_it_matters": "https://evil.com/x", "likely_actions": "x"}]
        got = sanitize_airdrop_watchlist(items)
        self.assertEqual(got[0]["project"], "A")
        self.assertNotIn("evil", got[0]["why_it_matters"])

    def test_apply_rank_response_picks_top_by_indices(self) -> None:
        orig = [
            {"project": "low"},
            {"project": "high"},
            {"project": "mid"},
        ]
        llm = {"recommended_count": 2, "ranked_indices": [1, 2, 0], "overall_note": "ok", "per_rank_notes": ["a", "b", "c"]}
        out = apply_airdrop_rank_response(llm, original_watchlist=orig)
        self.assertEqual(out["recommended_count"], 2)
        self.assertEqual(len(out["selected_items"]), 2)
        self.assertEqual(out["selected_items"][0]["project"], "high")
        self.assertEqual(out["selected_items"][1]["project"], "mid")

    def test_apply_rank_fills_missing_indices(self) -> None:
        orig = [{"project": "a"}, {"project": "b"}]
        llm = {"recommended_count": 2, "ranked_indices": [1]}
        out = apply_airdrop_rank_response(llm, original_watchlist=orig)
        self.assertEqual(out["ranked_indices"], [1, 0])
        self.assertEqual(len(out["selected_items"]), 2)


if __name__ == "__main__":
    unittest.main()
