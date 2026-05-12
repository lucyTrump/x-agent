import threading
import unittest

from x_agent.analysis_orchestrator import maybe_trigger_analysis, run_pending_analysis_once


class AnalysisOrchestratorTest(unittest.TestCase):
    def test_run_pending_analysis_once_returns_idle_without_selection(self) -> None:
        result = run_pending_analysis_once(
            load_pending_tweets_for_analysis=lambda collection_run_id=None, enforce_char_limit=True: None,
            analyze_ingest_batch=lambda metadata, rows, ingest_batch_id: {},
            collection_run_id='run-1',
        )

        self.assertEqual(result['analysisStatus'], 'idle')
        self.assertTrue(result['ok'])

    def test_run_pending_analysis_once_preserves_source_batch_ids(self) -> None:
        selection = {
            'ingest_batch_id': 11,
            'source_batch_ids': [11, 12],
            'metadata': {'collectionRunId': 'run-2'},
            'rows': [{'tweet_id': '1', 'content': 'hello'}],
        }

        result = run_pending_analysis_once(
            load_pending_tweets_for_analysis=lambda collection_run_id=None, enforce_char_limit=True: selection,
            analyze_ingest_batch=lambda metadata, rows, ingest_batch_id: {
                'analysisRunId': 3,
                'analysisStatus': 'success',
                'analysisSummary': 'ok',
                'analysisError': '',
                'markedTweetCount': 1,
                'telegramStatus': 'skipped',
                'telegramError': '',
            },
            collection_run_id='run-2',
            enforce_char_limit=False,
        )

        self.assertEqual(result['ingestBatchId'], 11)
        self.assertEqual(result['sourceBatchIds'], [11, 12])
        self.assertEqual(result['analysisStatus'], 'success')

    def test_maybe_trigger_analysis_blocks_during_collection(self) -> None:
        state = maybe_trigger_analysis(
            trigger_source='scheduler',
            normalize_collection_run_id=lambda value: str(value or '').strip(),
            get_pending_analysis_backlog=lambda collection_run_id=None: {'pendingTweetCount': 1},
            get_analysis_trigger_state=lambda backlog: {'triggerReady': True, 'triggerReason': 'enough_tweets'},
            is_collection_running=lambda: True,
            analysis_schedule_lock=threading.Lock(),
            is_analysis_busy=lambda: False,
            mark_dispatch_inflight=lambda value: None,
            start_dispatch_thread=lambda trigger_source, trigger_reason, collection_run_id, enforce_char_limit: None,
        )

        self.assertTrue(state['blockedByCollection'])
        self.assertFalse(state['dispatchStarted'])

    def test_maybe_trigger_analysis_starts_dispatch_when_ready(self) -> None:
        started = {}
        inflight = {'value': False}

        state = maybe_trigger_analysis(
            trigger_source='manual',
            normalize_collection_run_id=lambda value: str(value or '').strip(),
            get_pending_analysis_backlog=lambda collection_run_id=None: {'pendingTweetCount': 3},
            get_analysis_trigger_state=lambda backlog: {'triggerReady': True, 'triggerReason': 'enough_chars'},
            is_collection_running=lambda: False,
            analysis_schedule_lock=threading.Lock(),
            is_analysis_busy=lambda: inflight['value'],
            mark_dispatch_inflight=lambda value: inflight.__setitem__('value', value),
            start_dispatch_thread=lambda trigger_source, trigger_reason, collection_run_id, enforce_char_limit: started.update({
                'trigger_source': trigger_source,
                'trigger_reason': trigger_reason,
                'collection_run_id': collection_run_id,
                'enforce_char_limit': enforce_char_limit,
            }),
            collection_run_id='run-3',
        )

        self.assertTrue(state['dispatchStarted'])
        self.assertFalse(state['dispatchBusy'])
        self.assertEqual(started['trigger_source'], 'manual')
        self.assertEqual(started['trigger_reason'], 'enough_chars')
        self.assertEqual(started['collection_run_id'], 'run-3')
        self.assertTrue(inflight['value'])


if __name__ == '__main__':
    unittest.main()