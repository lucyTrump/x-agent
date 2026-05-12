import unittest

from x_agent.analysis_prompt_template import (
    INPUT_JSON_PLACEHOLDER,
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


if __name__ == "__main__":
    unittest.main()
