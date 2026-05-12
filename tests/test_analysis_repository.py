import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from x_agent.repositories.analysis_repository import (
    ensure_analysis_db_schema,
    load_analysis_run_count,
    load_latest_analysis_run_summary,
    load_latest_success_input_json,
    load_recent_analysis_runs,
    save_analysis_run,
)


class AnalysisRepositoryTest(unittest.TestCase):
    def setUp(self) -> None:
        fd, path = tempfile.mkstemp(suffix='-analysis.db')
        os.close(fd)
        self.analysis_db_path = Path(path)
        with sqlite3.connect(self.analysis_db_path) as conn:
            conn.executescript(
                """
                CREATE TABLE analysis_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ingest_batch_id INTEGER,
                    collection_run_id TEXT NOT NULL DEFAULT '',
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
                    tweet_count INTEGER NOT NULL DEFAULT 0,
                    telegram_status TEXT NOT NULL DEFAULT '',
                    telegram_error TEXT NOT NULL DEFAULT ''
                );
                """
            )

    def tearDown(self) -> None:
        try:
            os.remove(self.analysis_db_path)
        except FileNotFoundError:
            pass

    def test_save_analysis_run_persists_row(self) -> None:
        analysis_run_id = save_analysis_run(
            self.analysis_db_path,
            ingest_batch_id=5,
            collection_run_id='run-1',
            created_at='2026-04-26T00:00:00Z',
            model='gpt-test',
            status='success',
            prompt_text='prompt',
            input_payload={'tweets': []},
            report={'executive_summary': 'ok'},
            raw_response_text='raw',
            error_message='',
            page_url='https://x.com/home',
            page_title='X Home',
            tweet_count=2,
        )

        self.assertEqual(analysis_run_id, 1)
        with sqlite3.connect(self.analysis_db_path) as conn:
            row = conn.execute(
                'SELECT ingest_batch_id, collection_run_id, status, tweet_count FROM analysis_runs WHERE id = 1'
            ).fetchone()
        self.assertEqual(row, (5, 'run-1', 'success', 2))

    def test_load_latest_analysis_run_summary_returns_latest_row(self) -> None:
        save_analysis_run(
            self.analysis_db_path,
            ingest_batch_id=5,
            collection_run_id='run-1',
            created_at='2026-04-26T00:00:00Z',
            model='gpt-test',
            status='success',
            prompt_text='prompt',
            input_payload={'tweets': []},
            report={'executive_summary': 'ok'},
            raw_response_text='raw',
            error_message='',
            page_url='https://x.com/home',
            page_title='X Home',
            tweet_count=2,
        )
        save_analysis_run(
            self.analysis_db_path,
            ingest_batch_id=6,
            collection_run_id='run-2',
            created_at='2026-04-26T01:00:00Z',
            model='gpt-test',
            status='error',
            prompt_text='prompt',
            input_payload={'tweets': []},
            report={},
            raw_response_text='raw',
            error_message='boom',
            page_url='https://x.com/home',
            page_title='X Home',
            tweet_count=3,
        )

        row = load_latest_analysis_run_summary(self.analysis_db_path, ensure_schema=lambda: None)

        self.assertIsNotNone(row)
        self.assertEqual(int(row['ingest_batch_id']), 6)
        self.assertEqual(str(row['status']), 'error')

    def test_load_recent_analysis_runs_honors_limit(self) -> None:
        for batch_id in range(3):
            save_analysis_run(
                self.analysis_db_path,
                ingest_batch_id=batch_id + 1,
                collection_run_id=f'run-{batch_id + 1}',
                created_at=f'2026-04-26T0{batch_id}:00:00Z',
                model='gpt-test',
                status='success',
                prompt_text='prompt',
                input_payload={'tweets': []},
                report={'executive_summary': 'ok'},
                raw_response_text='raw',
                error_message='',
                page_url='https://x.com/home',
                page_title='X Home',
                tweet_count=batch_id + 1,
            )

        rows = load_recent_analysis_runs(self.analysis_db_path, ensure_schema=lambda: None, limit=2)

        self.assertEqual(len(rows), 2)
        self.assertEqual(int(rows[0]['ingest_batch_id']), 3)
        self.assertEqual(int(rows[1]['ingest_batch_id']), 2)

    def test_load_recent_analysis_runs_honors_offset(self) -> None:
        for batch_id in range(4):
            save_analysis_run(
                self.analysis_db_path,
                ingest_batch_id=batch_id + 1,
                collection_run_id=f'run-{batch_id + 1}',
                created_at=f'2026-04-26T0{batch_id}:00:00Z',
                model='gpt-test',
                status='success',
                prompt_text='prompt',
                input_payload={'tweets': []},
                report={'executive_summary': 'ok'},
                raw_response_text='raw',
                error_message='',
                page_url='https://x.com/home',
                page_title='X Home',
                tweet_count=batch_id + 1,
            )

        rows = load_recent_analysis_runs(self.analysis_db_path, ensure_schema=lambda: None, limit=2, offset=1)

        self.assertEqual(len(rows), 2)
        self.assertEqual(int(rows[0]['ingest_batch_id']), 3)
        self.assertEqual(int(rows[1]['ingest_batch_id']), 2)

    def test_load_analysis_run_count_returns_total(self) -> None:
        for batch_id in range(3):
            save_analysis_run(
                self.analysis_db_path,
                ingest_batch_id=batch_id + 1,
                collection_run_id=f'run-{batch_id + 1}',
                created_at=f'2026-04-26T0{batch_id}:00:00Z',
                model='gpt-test',
                status='success',
                prompt_text='prompt',
                input_payload={'tweets': []},
                report={'executive_summary': 'ok'},
                raw_response_text='raw',
                error_message='',
                page_url='https://x.com/home',
                page_title='X Home',
                tweet_count=batch_id + 1,
            )

        total = load_analysis_run_count(self.analysis_db_path, ensure_schema=lambda: None)
        self.assertEqual(total, 3)

    def test_load_latest_success_input_json(self) -> None:
        payload = {"tweet_count": 2, "tweets": [{"tweet_id": "9"}]}
        save_analysis_run(
            self.analysis_db_path,
            ingest_batch_id=1,
            collection_run_id="r1",
            created_at="2026-04-26T01:00:00Z",
            model="gpt-test",
            status="success",
            prompt_text="p",
            input_payload=payload,
            report={"executive_summary": "x"},
            raw_response_text="raw",
            error_message="",
            page_url="",
            page_title="",
            tweet_count=2,
        )
        got = load_latest_success_input_json(
            self.analysis_db_path,
            ensure_schema=lambda: ensure_analysis_db_schema(self.analysis_db_path),
        )
        self.assertEqual(got, payload)


if __name__ == '__main__':
    unittest.main()