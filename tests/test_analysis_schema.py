import os
import sqlite3
import tempfile
import unittest

import app


class AnalysisSchemaMigrationTest(unittest.TestCase):
    def setUp(self) -> None:
        analysis_fd, analysis_path = tempfile.mkstemp(suffix='-analysis.db')
        os.close(analysis_fd)
        self.analysis_path = analysis_path
        self.original_analysis_db_path = app.ANALYSIS_DB_PATH
        self.original_analysis_db_initialized = app._analysis_db_initialized
        app.ANALYSIS_DB_PATH = app.Path(analysis_path)
        app._analysis_db_initialized = False

    def tearDown(self) -> None:
        app.ANALYSIS_DB_PATH = self.original_analysis_db_path
        app._analysis_db_initialized = self.original_analysis_db_initialized
        try:
            os.remove(self.analysis_path)
        except FileNotFoundError:
            pass

    def test_ensure_analysis_db_schema_upgrades_legacy_table_before_index(self) -> None:
        with sqlite3.connect(app.ANALYSIS_DB_PATH) as conn:
            conn.executescript(
                """
                CREATE TABLE analysis_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ingest_batch_id INTEGER,
                    created_at TEXT NOT NULL,
                    model TEXT NOT NULL,
                    status TEXT NOT NULL,
                    prompt_text TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    report_json TEXT NOT NULL DEFAULT '',
                    raw_response_text TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    page_url TEXT,
                    page_title TEXT,
                    tweet_count INTEGER NOT NULL DEFAULT 0
                );
                """
            )

        app._ensure_analysis_db_schema()

        with sqlite3.connect(app.ANALYSIS_DB_PATH) as conn:
            columns = {
                row[1]
                for row in conn.execute("PRAGMA table_info(analysis_runs)").fetchall()
            }
            indexes = {
                row[1]
                for row in conn.execute("PRAGMA index_list(analysis_runs)").fetchall()
            }

        self.assertIn('collection_run_id', columns)
        self.assertIn('telegram_status', columns)
        self.assertIn('telegram_error', columns)
        self.assertIn('idx_analysis_runs_collection_run_id', indexes)


if __name__ == '__main__':
    unittest.main()