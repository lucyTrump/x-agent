import os
import tempfile
import unittest
from pathlib import Path

from x_agent.common import append_query_params, iso_to_unix, normalize_collection_run_id, utc_iso_z_from_timestamp
from x_agent.settings import env_int, load_env_file


class SettingsHelpersTest(unittest.TestCase):
    def test_load_env_file_preserves_existing_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text('FOO=123\nBAR="abc"\n', encoding="utf-8")
            os.environ["FOO"] = "999"
            os.environ.pop("BAR", None)
            load_env_file(env_path)
            self.assertEqual(os.environ["FOO"], "999")
            self.assertEqual(os.environ["BAR"], "abc")

    def test_env_int_falls_back_on_invalid_values(self) -> None:
        os.environ["BAD_INT"] = "abc"
        self.assertEqual(env_int("BAD_INT", 7), 7)


class CommonHelpersTest(unittest.TestCase):
    def test_append_query_params_merges_existing_query(self) -> None:
        out = append_query_params("http://localhost:8787/upload?x=1", {"collectionRunId": "r-1"})
        self.assertEqual(out, "http://localhost:8787/upload?x=1&collectionRunId=r-1")

    def test_iso_to_unix_handles_invalid_values(self) -> None:
        self.assertEqual(iso_to_unix(""), 0.0)
        self.assertEqual(iso_to_unix("not-an-iso"), 0.0)

    def test_collection_id_normalization(self) -> None:
        self.assertEqual(normalize_collection_run_id("  run-1  "), "run-1")

    def test_utc_iso_z_from_timestamp(self) -> None:
        self.assertEqual(utc_iso_z_from_timestamp(0), "")
        self.assertEqual(utc_iso_z_from_timestamp(1777161600), "2026-04-26T00:00:00Z")


if __name__ == "__main__":
    unittest.main()
