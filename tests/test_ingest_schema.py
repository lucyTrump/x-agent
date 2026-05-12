import os
import sqlite3
import tempfile
import unittest

import app


class IngestSchemaMigrationTest(unittest.TestCase):
    def setUp(self) -> None:
        db_fd, db_path = tempfile.mkstemp(suffix="-x-agent.db")
        os.close(db_fd)
        self.db_path = db_path
        self.original_db_path = app.DB_PATH
        self.original_db_initialized = app._db_initialized
        app.DB_PATH = app.Path(db_path)
        app._db_initialized = False

    def tearDown(self) -> None:
        app.DB_PATH = self.original_db_path
        app._db_initialized = self.original_db_initialized
        try:
            os.remove(self.db_path)
        except FileNotFoundError:
            pass

    def test_ensure_db_schema_upgrades_legacy_tables_and_baselines_unanalyzed_rows(self) -> None:
        with sqlite3.connect(app.DB_PATH) as conn:
            conn.executescript(
                """
                CREATE TABLE tweets (
                    tweet_id TEXT PRIMARY KEY NOT NULL,
                    handle TEXT,
                    tweet_datetime TEXT,
                    url TEXT NOT NULL,
                    content TEXT NOT NULL,
                    page_url TEXT,
                    page_title TEXT,
                    ingest_batch_id INTEGER,
                    first_seen_at TEXT NOT NULL,
                    last_updated_at TEXT NOT NULL
                );
                CREATE TABLE ingest_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at TEXT NOT NULL,
                    page_url TEXT,
                    page_title TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                INSERT INTO tweets (
                    tweet_id, handle, tweet_datetime, url, content,
                    page_url, page_title, ingest_batch_id, first_seen_at, last_updated_at
                ) VALUES (
                    '1001', 'alice', '', 'https://x.com/alice/status/1001', 'hello',
                    'https://x.com/home', 'X Home', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                );
                """
            )
            conn.commit()

        app._ensure_db_schema()

        with sqlite3.connect(app.DB_PATH) as conn:
            tweet_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(tweets)").fetchall()
            }
            ingest_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(ingest_batches)").fetchall()
            }
            indexes = {
                row[1] for row in conn.execute("PRAGMA index_list(tweets)").fetchall()
            }
            ingest_indexes = {
                row[1] for row in conn.execute("PRAGMA index_list(ingest_batches)").fetchall()
            }
            tweet_row = conn.execute(
                "SELECT is_analyzed, analyzed_at, last_analysis_run_id, content_html FROM tweets WHERE tweet_id = '1001'"
            ).fetchone()
            baseline = conn.execute(
                "SELECT value FROM app_meta WHERE key = ? LIMIT 1",
                ("legacy_unanalyzed_baselined_v1",),
            ).fetchone()

        self.assertIn("content_html", tweet_columns)
        self.assertIn("is_analyzed", tweet_columns)
        self.assertIn("analyzed_at", tweet_columns)
        self.assertIn("last_analysis_run_id", tweet_columns)
        self.assertIn("collection_run_id", ingest_columns)
        self.assertIn("idx_tweets_is_analyzed", indexes)
        self.assertIn("idx_ingest_batches_collection_run_id", ingest_indexes)
        self.assertEqual(tweet_row[0], 1)
        self.assertTrue(tweet_row[1])
        self.assertIsNone(tweet_row[2])
        self.assertEqual(tweet_row[3], "")
        self.assertIsNotNone(baseline)


if __name__ == "__main__":
    unittest.main()