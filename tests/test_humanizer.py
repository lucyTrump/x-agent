import json
import unittest
from unittest.mock import patch

from x_agent.analysis_prompt_template import build_standalone_humanizer_system_prompt
from x_agent.humanizer import (
    MAX_HUMANIZE_INPUT_CHARS,
    build_humanize_user_message,
    normalize_humanize_output,
    validate_humanize_text,
)


class HumanizerModuleTest(unittest.TestCase):
    def test_validate_rejects_empty(self) -> None:
        with self.assertRaises(ValueError):
            validate_humanize_text("   ")

    def test_validate_rejects_too_long(self) -> None:
        with self.assertRaises(ValueError):
            validate_humanize_text("x" * (MAX_HUMANIZE_INPUT_CHARS + 1))

    def test_build_user_message(self) -> None:
        msg = build_humanize_user_message("hello")
        self.assertIn("hello", msg)
        self.assertIn("Humanize", msg)

    def test_normalize_strips_fence(self) -> None:
        self.assertEqual(normalize_humanize_output("```\nline\n```"), "line")

    def test_standalone_system_has_patterns_not_json_schema(self) -> None:
        system = build_standalone_humanizer_system_prompt()
        self.assertIn("CONTENT PATTERNS", system)
        self.assertIn("ONLY the final rewritten text", system)
        self.assertNotIn("variants", system.lower())


class HumanizeRouteTest(unittest.TestCase):
    def setUp(self) -> None:
        import app as app_module

        self.app = app_module.app
        self.client = self.app.test_client()
        self.app.config["TESTING"] = True

    def test_humanize_requires_text(self) -> None:
        import app as app_module

        with patch.object(app_module, "_llm_integration_ready", return_value=True):
            r = self.client.post("/analysis/publish/humanize", json={"text": "  "})
        self.assertEqual(r.status_code, 400)

    @patch("app._call_humanize_llm", return_value="润色后的正文")
    @patch("app._llm_integration_ready", return_value=True)  # noqa: patch on module
    def test_humanize_ok(self, _ready, _llm) -> None:
        r = self.client.post("/analysis/publish/humanize", json={"text": "原始文案"})
        self.assertEqual(r.status_code, 200)
        data = json.loads(r.data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["output"], "润色后的正文")


if __name__ == "__main__":
    unittest.main()
