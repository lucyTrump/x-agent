import unittest

from x_agent.analysis_prompt_template import (
    INPUT_JSON_PLACEHOLDER,
    _HUMANIZER_SYSTEM,
    build_localize_system_prompt,
    build_localize_user_prompt,
    factory_prompt_pack,
    normalize_prompt_pack,
    render_user_prompt,
    resolve_profile_for_metadata,
    validate_prompt_pack,
)


class AnalysisPromptTemplateTest(unittest.TestCase):
    def test_factory_pack_validates(self) -> None:
        p = factory_prompt_pack()
        err, warn = validate_prompt_pack(p)
        self.assertEqual(err, [])
        self.assertEqual(warn, [])

    def test_missing_placeholder_errors(self) -> None:
        p = factory_prompt_pack()
        p["profiles"][0]["userTemplate"] = p["profiles"][0]["userTemplate"].replace(INPUT_JSON_PLACEHOLDER, "")
        err, _ = validate_prompt_pack(p)
        self.assertTrue(any("占位符" in x for x in err))

    def test_strict_mode_requires_keys(self) -> None:
        p = factory_prompt_pack()
        p["profiles"][0]["strictOutputKeys"] = True
        p["profiles"][0]["userTemplate"] = INPUT_JSON_PLACEHOLDER
        err, _ = validate_prompt_pack(p)
        self.assertTrue(err)

    def test_resolve_by_collection_run_id(self) -> None:
        p = normalize_prompt_pack(
            {
                "defaultProfileId": "a",
                "profiles": [
                    {"id": "a", "label": "A", "matchCollectionRunId": "", "systemPrompt": "s", "userTemplate": INPUT_JSON_PLACEHOLDER, "strictOutputKeys": False},
                    {"id": "b", "label": "B", "matchCollectionRunId": "run-x", "systemPrompt": "sb", "userTemplate": INPUT_JSON_PLACEHOLDER, "strictOutputKeys": False},
                ],
            }
        )
        prof = resolve_profile_for_metadata(p, {"collectionRunId": "run-x"})
        self.assertEqual(prof["id"], "b")

    def test_render_user_prompt(self) -> None:
        out = render_user_prompt("pre " + INPUT_JSON_PLACEHOLDER + " post", {"tweet_count": 0, "tweets": []})
        self.assertIn('"tweet_count": 0', out)
        self.assertNotIn(INPUT_JSON_PLACEHOLDER, out)

    def test_default_user_template_excludes_humanizer_and_targets_english(self) -> None:
        tpl = factory_prompt_pack()["profiles"][0]["userTemplate"]
        self.assertIn("英文", tpl)
        self.assertNotIn(_HUMANIZER_SYSTEM, tpl)

    def test_build_localize_system_prompt_includes_patterns_not_draft_format(self) -> None:
        system = build_localize_system_prompt()
        self.assertIn("anti-AI patterns", system)
        self.assertIn("CONTENT PATTERNS", system)
        self.assertNotIn("## Output Format", system)
        self.assertNotIn("Draft rewrite", system)

    def test_build_localize_user_prompt_embeds_report_json(self) -> None:
        user = build_localize_user_prompt({"executive_summary": "weak signal", "key_narratives": []})
        self.assertIn("weak signal", user)
        self.assertIn("Simplified Chinese", user)


if __name__ == "__main__":
    unittest.main()
