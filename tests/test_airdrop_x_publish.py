import unittest

from x_agent.airdrop_x_publish import (
    AIRDROP_DRAFT_VARIANT_COUNT,
    apply_airdrop_draft_response,
    apply_airdrop_rank_response,
    build_airdrop_draft_system_prompt,
    build_airdrop_draft_user_message,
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

    def test_draft_system_includes_humanizer_not_fixed_styles(self) -> None:
        system = build_airdrop_draft_system_prompt()
        self.assertIn("humanizer", system.lower())
        self.assertIn("CONTENT PATTERNS", system)
        self.assertNotIn("保守观察型", system)
        self.assertIn(str(AIRDROP_DRAFT_VARIANT_COUNT), system)

    def test_draft_user_message_requests_three_freeform_variants(self) -> None:
        msg = build_airdrop_draft_user_message(selected_items=[{"project": "Monad", "why": "社区持续讨论"}])
        self.assertIn("exactly 3", msg)
        self.assertIn("humanizer", msg.lower())
        self.assertNotIn("保守观察型", msg)
        self.assertNotIn("终于有人成功了", msg)
        self.assertIn("总结如下", msg)

    def test_apply_draft_response_rewrites_template_like_opening(self) -> None:
        out = apply_airdrop_draft_response(
            {
                "variants": [
                    {
                        "style": "先观望",
                        "main_tweet": "这批空投项目热度又起来了。Monad 社区持续讨论。我会先观察。",
                        "thread": [],
                        "hashtags_line": "#Airdrop",
                        "ai_taste_score": 2,
                    }
                ]
            }
        )
        first_line = out["main_tweet"].split("\n", 1)[0]
        self.assertNotRegex(first_line, r"^[🔥✨⚠️📌🧵🪂👀✅❌💡🔍📝]*\s*这(类|批|条)")
        self.assertIn("Monad", out["main_tweet"])

    def test_apply_draft_response_preserves_model_formatting(self) -> None:
        llm = {
            "variants": [
                {
                    "style": "短帖",
                    "main_tweet": "Monad 这个热度有点持续了。我不会马上冲，但会先放进观察名单。",
                    "thread": ["空投这事最怕的不是没做，是做了一堆低质量交互。"],
                    "hashtags_line": "#Airdrop",
                    "ai_taste_score": 2,
                    "needs_rewrite": False,
                }
            ],
            "selected_variant_index": 0,
        }
        out = apply_airdrop_draft_response(llm)
        main = out["main_tweet"]
        self.assertIn("Monad", main)
        self.assertNotIn("先放 watchlist", main)

    def test_apply_draft_response_normalizes_variants_and_picks_best(self) -> None:
        llm = {
            "variants": [
                {
                    "style": "研报腔",
                    "main_tweet": "总结如下：Monad 值得关注 https://x.com/a/status/1",
                    "thread": [],
                    "hashtags_line": "#Airdrop",
                    "ai_taste_score": 8,
                    "needs_rewrite": True,
                },
                {
                    "style": "自然",
                    "main_tweet": "Monad 这个热度有点持续了。\n\n我不会马上冲，但会先放进观察名单。",
                    "thread": ["空投这事，最怕的不是没做，是做了一堆低质量交互。"],
                    "hashtags_line": "#Airdrop",
                    "ai_taste_score": 2,
                    "needs_rewrite": False,
                },
            ]
        }
        out = apply_airdrop_draft_response(llm)
        self.assertEqual(len(out["variants"]), 2)
        self.assertEqual(out["selected_variant_index"], 1)
        self.assertIn("Monad", out["main_tweet"])
        self.assertNotIn("http", out["variants"][0]["main_tweet"].lower())
        self.assertTrue(out["variants"][0]["needs_rewrite"])

    def test_apply_draft_response_keeps_backward_compatible_single_draft(self) -> None:
        out = apply_airdrop_draft_response({"main_tweet": "先观察，不急。", "thread": [], "hashtags_line": "#Airdrop"})
        self.assertTrue(out["main_tweet"].startswith("👀"))
        self.assertIn("先观察", out["main_tweet"])
        self.assertEqual(len(out["variants"]), 1)
        self.assertEqual(out["variants"][0]["style"], "默认")

    def test_apply_draft_response_caps_at_three_variants(self) -> None:
        variants = [
            {
                "style": f"v{i}",
                "main_tweet": f"tweet {i}",
                "thread": [],
                "hashtags_line": "",
                "ai_taste_score": i,
            }
            for i in range(5)
        ]
        out = apply_airdrop_draft_response({"variants": variants})
        self.assertEqual(len(out["variants"]), 3)


if __name__ == "__main__":
    unittest.main()
