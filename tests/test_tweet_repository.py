import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from x_agent.repositories.tweet_repository import load_data_browser_page


class TweetRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        fd, path = tempfile.mkstemp(suffix='-x-agent.db')
        os.close(fd)
        self.db_path = Path(path)
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(
                """
                CREATE TABLE ingest_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at TEXT,
                    page_url TEXT,
                    page_title TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE tweets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ingest_batch_id INTEGER,
                    tweet_id TEXT,
                    handle TEXT,
                    tweet_datetime TEXT,
                    url TEXT,
                    content TEXT,
                    content_html TEXT,
                    last_updated_at TEXT,
                    is_analyzed INTEGER DEFAULT 0
                );
                """
            )
            conn.execute(
                "INSERT INTO ingest_batches (received_at, page_url, page_title, metadata_json) VALUES (?, ?, ?, '{}')",
                ('2026-04-26T00:00:00Z', 'https://x.com/home', 'X Home'),
            )
            conn.execute(
                "INSERT INTO ingest_batches (received_at, page_url, page_title, metadata_json) VALUES (?, ?, ?, '{}')",
                ('2026-04-26T01:00:00Z', 'https://x.com/explore', 'X Explore'),
            )
            conn.execute(
                "INSERT INTO tweets (ingest_batch_id, tweet_id, handle, tweet_datetime, url, content, content_html, last_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (1, '100', 'alpha', '2026-04-26T00:00:00Z', 'https://x.com/a/status/100', 'hello', '<span>hello</span>', '2026-04-26T00:00:00Z'),
            )
            conn.execute(
                "INSERT INTO tweets (ingest_batch_id, tweet_id, handle, tweet_datetime, url, content, content_html, last_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (2, '200', 'beta', '2026-04-26T01:00:00Z', 'https://x.com/b/status/200', 'world', '<span>world</span>', '2026-04-26T01:00:00Z'),
            )
            conn.commit()

    def tearDown(self) -> None:
        try:
            os.remove(self.db_path)
        except FileNotFoundError:
            pass

    def test_load_data_browser_page_returns_recent_rows_and_batches(self) -> None:
        page = load_data_browser_page(self.db_path, limit=10, offset=0, recent_batch_limit=15)

        self.assertEqual(page['total'], 2)
        self.assertEqual(str(page['rows'][0]['tweet_id']), '200')
        self.assertEqual(str(page['batches'][0]['page_title']), 'X Explore')

    def test_load_data_browser_page_honors_limit_and_offset(self) -> None:
        page = load_data_browser_page(self.db_path, limit=1, offset=1, recent_batch_limit=1)

        self.assertEqual(len(page['rows']), 1)
        self.assertEqual(str(page['rows'][0]['tweet_id']), '100')
        self.assertEqual(len(page['batches']), 1)


if __name__ == '__main__':
    unittest.main()