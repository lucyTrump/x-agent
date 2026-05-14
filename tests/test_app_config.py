import unittest
from pathlib import Path

from x_agent.app_config import load_app_config


class AppConfigTest(unittest.TestCase):
    def test_load_app_config_uses_defaults(self) -> None:
        config = load_app_config(Path("/tmp/x-agent"))

        self.assertEqual(config.default_db_path, Path("/tmp/x-agent/data/x-agent.db"))
        self.assertEqual(config.default_analysis_db_path, Path("/tmp/x-agent/data/x-agent-analysis.db"))
        self.assertEqual(config.default_upload_endpoint, "http://127.0.0.1:8787/upload")
        self.assertEqual(config.openai_model, "gpt-5.5")
        self.assertEqual(config.analysis_poll_sec, 900)
        self.assertGreaterEqual(config.analysis_timeout_sec, 120)
        self.assertEqual(config.agent_ws_stale_after_sec, 45)


if __name__ == "__main__":
    unittest.main()