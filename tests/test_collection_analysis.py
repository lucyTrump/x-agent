import os
import tempfile
import unittest

import app


class CollectionAnalysisIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        db_fd, db_path = tempfile.mkstemp(suffix='-x-agent.db')
        os.close(db_fd)
        analysis_fd, analysis_path = tempfile.mkstemp(suffix='-analysis.db')
        os.close(analysis_fd)
        self.db_path = db_path
        self.analysis_path = analysis_path
        self.original_db_path = app.DB_PATH
        self.original_analysis_db_path = app.ANALYSIS_DB_PATH
        self.original_db_initialized = app._db_initialized
        self.original_analysis_db_initialized = app._analysis_db_initialized
        self.original_analyze_ingest_batch = app.analyze_ingest_batch
        self.original_analysis_dispatch_inflight = app._analysis_schedule_state.dispatch_inflight
        app.DB_PATH = app.Path(db_path)
        app.ANALYSIS_DB_PATH = app.Path(analysis_path)
        app._db_initialized = False
        app._analysis_db_initialized = False
        app._analysis_schedule_state.dispatch_inflight = False
        app._ensure_db_schema()

    def tearDown(self) -> None:
        app.analyze_ingest_batch = self.original_analyze_ingest_batch
        app.DB_PATH = self.original_db_path
        app.ANALYSIS_DB_PATH = self.original_analysis_db_path
        app._db_initialized = self.original_db_initialized
        app._analysis_db_initialized = self.original_analysis_db_initialized
        app._analysis_schedule_state.dispatch_inflight = self.original_analysis_dispatch_inflight
        try:
            os.remove(self.db_path)
        except FileNotFoundError:
            pass
        try:
            os.remove(self.analysis_path)
        except FileNotFoundError:
            pass

    def test_run_pending_analysis_scopes_to_single_collection(self) -> None:
        collection_run_id = 'runseq-test-1'
        rows1 = [
            {'tweet_id': '1001', 'handle': 'a', 'tweet_datetime': '', 'url': 'https://x.com/a/status/1001', 'content': 'alpha' * 20, 'content_html': '<span>alpha</span>'},
            {'tweet_id': '1002', 'handle': 'a', 'tweet_datetime': '', 'url': 'https://x.com/a/status/1002', 'content': 'beta' * 20, 'content_html': '<span>beta</span>'},
        ]
        rows2 = [
            {'tweet_id': '1003', 'handle': 'b', 'tweet_datetime': '', 'url': 'https://x.com/b/status/1003', 'content': 'gamma' * 20, 'content_html': '<span>gamma</span>'},
            {'tweet_id': '1004', 'handle': 'b', 'tweet_datetime': '', 'url': 'https://x.com/b/status/1004', 'content': 'delta' * 20, 'content_html': '<span>delta</span>'},
        ]
        batch1 = app.ingest_tweet_rows_to_sqlite({'title': 't', 'url': 'u', 'collectionRunId': collection_run_id}, rows1)
        batch2 = app.ingest_tweet_rows_to_sqlite({'title': 't', 'url': 'u', 'collectionRunId': collection_run_id}, rows2)
        captured = {}

        def fake_analyze(metadata, rows, ingest_batch_id):
            captured['metadata'] = metadata
            captured['tweet_ids'] = [row['tweet_id'] for row in rows]
            captured['ingest_batch_id'] = ingest_batch_id
            return {
                'analysisRunId': 1,
                'analysisStatus': 'success',
                'analysisSummary': 'ok',
                'analysisError': '',
                'markedTweetCount': len(rows),
                'telegramStatus': 'skipped',
                'telegramError': '',
            }

        app.analyze_ingest_batch = fake_analyze
        result = app._run_pending_analysis_once(collection_run_id, enforce_char_limit=False)

        self.assertEqual(result['analysisStatus'], 'success')
        self.assertEqual(result['sourceBatchIds'], [batch1['ingestBatchId'], batch2['ingestBatchId']])
        self.assertEqual(captured['metadata']['collectionRunId'], collection_run_id)
        self.assertEqual(captured['metadata']['sourceBatchIds'], [batch1['ingestBatchId'], batch2['ingestBatchId']])
        self.assertEqual(captured['tweet_ids'], ['1002', '1001', '1004', '1003'])

    def test_scheduler_trigger_is_blocked_during_collection(self) -> None:
        app.ingest_tweet_rows_to_sqlite(
            {'title': 't', 'url': 'u', 'collectionRunId': 'runseq-test-2'},
            [{'tweet_id': '2001', 'handle': 'a', 'tweet_datetime': '', 'url': 'https://x.com/a/status/2001', 'content': 'alpha' * 500, 'content_html': '<span>alpha</span>'}],
        )
        with app._run_sequence_lock:
            state = app._maybe_trigger_analysis('scheduler')
        self.assertTrue(state['blockedByCollection'])
        self.assertFalse(state['dispatchStarted'])


if __name__ == '__main__':
    unittest.main()
