import unittest

from x_agent.openai_catalog import normalize_llm_baseurl, normalize_catalog_entry_for_storage


class OpenAiCatalogTest(unittest.TestCase):
    def test_normalize_llm_baseurl_strips_v1_suffix(self) -> None:
        self.assertEqual(normalize_llm_baseurl("https://api.openai.com/v1"), "https://api.openai.com")
        self.assertEqual(normalize_llm_baseurl("https://api.openai.com/v1/"), "https://api.openai.com")
        self.assertEqual(normalize_llm_baseurl("https://host/"), "https://host")

    def test_normalize_catalog_entry_for_storage(self) -> None:
        raw = {
            "id": "abc",
            "baseurl": "https://x.com/v1",
            "key": " sk ",
            "models": ["m1", "m2"],
            "modelsFetchedAt": "t",
        }
        out = normalize_catalog_entry_for_storage(raw)
        self.assertIsNotNone(out)
        self.assertEqual(out["baseurl"], "https://x.com")
        self.assertEqual(out["key"], "sk")
        self.assertEqual(out["models"], ["m1", "m2"])


if __name__ == "__main__":
    unittest.main()
