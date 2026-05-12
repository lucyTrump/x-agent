import os
import tempfile
import unittest
from pathlib import Path

from x_agent.repositories.settings_repository import ensure_settings_db_schema, load_settings, save_settings


class SettingsRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        fd, path = tempfile.mkstemp(suffix="-settings.db")
        os.close(fd)
        self.settings_db_path = Path(path)

    def tearDown(self) -> None:
        try:
            os.remove(self.settings_db_path)
        except FileNotFoundError:
            pass

    def test_save_and_load_settings(self) -> None:
        ensure_settings_db_schema(self.settings_db_path)
        save_settings(
            self.settings_db_path,
            {"analysis_poll_sec": 123, "default_run_rounds": 7},
            updated_at="2026-04-26T00:00:00Z",
        )

        loaded = load_settings(self.settings_db_path)

        self.assertEqual(loaded["analysis_poll_sec"], 123)
        self.assertEqual(loaded["default_run_rounds"], 7)


if __name__ == "__main__":
    unittest.main()
