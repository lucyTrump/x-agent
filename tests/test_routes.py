import os
import tempfile
import unittest

import app


class _FakeAliveThread:
    def is_alive(self) -> bool:
        return True


class _FakeScheduleThread:
    def __init__(self, target=None, args=None, name=None, daemon=None):
        self.target = target
        self.args = args or ()
        self.name = name
        self.daemon = daemon
        self.started = False

    def start(self) -> None:
        self.started = True

    def is_alive(self) -> bool:
        return self.started

    def join(self, timeout=None) -> None:
        return None


class RouteIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        db_fd, db_path = tempfile.mkstemp(suffix='-x-agent.db')
        os.close(db_fd)
        analysis_fd, analysis_path = tempfile.mkstemp(suffix='-analysis.db')
        os.close(analysis_fd)
        settings_fd, settings_path = tempfile.mkstemp(suffix='-settings.db')
        os.close(settings_fd)
        self.db_path = db_path
        self.analysis_path = analysis_path
        self.settings_path = settings_path
        self.airdrop_publish_path = app.Path(settings_path).parent / 'airdrop-publish-test.db'
        self.client = app.app.test_client()

        self.original_db_path = app.DB_PATH
        self.original_analysis_db_path = app.ANALYSIS_DB_PATH
        self.original_settings_db_path = app.SETTINGS_DB_PATH
        self.original_airdrop_publish_db_path = app.AIRDROP_PUBLISH_DB_PATH
        self.original_db_initialized = app._db_initialized
        self.original_analysis_db_initialized = app._analysis_db_initialized
        self.original_ensure_analysis_schedule_started = app._ensure_analysis_schedule_started
        self.original_clean_primary_column_html = app.clean_primary_column_html
        self.original_extract_tweet_rows_from_cleaned_html = app.extract_tweet_rows_from_cleaned_html
        self.original_execute_run_sequence = app._execute_run_sequence
        self.original_schedule_thread = app._run_sequence_schedule_state.thread
        self.original_schedule_interval_sec = app._run_sequence_schedule_state.interval_sec
        self.original_schedule_next_due_unix = app._run_sequence_schedule_state.next_due_unix
        self.original_last_run_sequence_at_iso = app._run_sequence_schedule_state.last_run_at_iso
        self.original_require_agent_connected = app._require_agent_connected
        self.original_threading_thread = app.threading.Thread
        self.original_schedule_template_body = dict(app._run_sequence_schedule_state.template_body)
        self.original_schedule_last_immediate = app._run_sequence_schedule_state.last_immediate
        self.original_schedule_enabled = app._run_sequence_schedule_state.enabled
        self.original_last_run_sequence_error = app._run_sequence_schedule_state.last_error
        self.original_analysis_poll_sec = app.ANALYSIS_POLL_SEC
        self.original_analysis_max_tweets_hard = app.ANALYSIS_MAX_TWEETS_HARD
        self.original_analysis_max_chars = app.ANALYSIS_MAX_CHARS
        self.original_analysis_timeout_sec = app.ANALYSIS_TIMEOUT_SEC
        self.original_analysis_trigger_min_tweets = app.ANALYSIS_TRIGGER_MIN_TWEETS
        self.original_analysis_trigger_min_chars = app.ANALYSIS_TRIGGER_MIN_CHARS
        self.original_default_run_rounds = app.DEFAULT_RUN_ROUNDS
        self.original_default_scroll_lines = app.DEFAULT_SCROLL_LINES
        self.original_default_scroll_tick_px = app.DEFAULT_SCROLL_TICK_PX
        self.original_default_after_open_delay_sec = app.DEFAULT_AFTER_OPEN_DELAY_SEC
        self.original_default_close_task_timeout_sec = app.DEFAULT_CLOSE_TASK_TIMEOUT_SEC
        self.original_default_capture_task_timeout_sec = app.DEFAULT_CAPTURE_TASK_TIMEOUT_SEC
        self.original_schedule_interval_sec_default = app.SCHEDULE_INTERVAL_SEC_DEFAULT
        self.original_openai_baseurl = app.OPENAI_BASEURL
        self.original_openai_model = app.OPENAI_MODEL
        self.original_openai_key = app.OPENAI_KEY
        self.original_telegram_chat_id = app.TELEGRAM_CHAT_ID
        self.original_telegram_bot_token = app.TELEGRAM_BOT_TOKEN
        self.original_get_agent_ws_status = app._get_agent_ws_status
        self.original_execute_run_sequence_flow = app.execute_run_sequence

        app.DB_PATH = app.Path(db_path)
        app.ANALYSIS_DB_PATH = app.Path(analysis_path)
        app.SETTINGS_DB_PATH = app.Path(settings_path)
        app.AIRDROP_PUBLISH_DB_PATH = self.airdrop_publish_path
        app._db_initialized = False
        app._analysis_db_initialized = False
        app._run_sequence_schedule_state.thread = None
        app._run_sequence_schedule_state.enabled = False
        app._run_sequence_schedule_state.interval_sec = 900
        app._run_sequence_schedule_state.next_due_unix = 0.0
        app._run_sequence_schedule_state.last_run_at_iso = ''
        app._run_sequence_schedule_state.template_body = {}
        app._run_sequence_schedule_state.last_immediate = False
        app._run_sequence_schedule_state.last_error = ''
        app._schedule_stop.clear()
        app._ensure_db_schema()

    def tearDown(self) -> None:
        app.DB_PATH = self.original_db_path
        app.ANALYSIS_DB_PATH = self.original_analysis_db_path
        app.SETTINGS_DB_PATH = self.original_settings_db_path
        app.AIRDROP_PUBLISH_DB_PATH = self.original_airdrop_publish_db_path
        app._db_initialized = self.original_db_initialized
        app._analysis_db_initialized = self.original_analysis_db_initialized
        app._ensure_analysis_schedule_started = self.original_ensure_analysis_schedule_started
        app.clean_primary_column_html = self.original_clean_primary_column_html
        app.extract_tweet_rows_from_cleaned_html = self.original_extract_tweet_rows_from_cleaned_html
        app._execute_run_sequence = self.original_execute_run_sequence
        app._run_sequence_schedule_state.thread = self.original_schedule_thread
        app._run_sequence_schedule_state.interval_sec = self.original_schedule_interval_sec
        app._run_sequence_schedule_state.next_due_unix = self.original_schedule_next_due_unix
        app._run_sequence_schedule_state.last_run_at_iso = self.original_last_run_sequence_at_iso
        app._require_agent_connected = self.original_require_agent_connected
        app.threading.Thread = self.original_threading_thread
        app._run_sequence_schedule_state.template_body = self.original_schedule_template_body
        app._run_sequence_schedule_state.last_immediate = self.original_schedule_last_immediate
        app._run_sequence_schedule_state.enabled = self.original_schedule_enabled
        app._run_sequence_schedule_state.last_error = self.original_last_run_sequence_error
        app.ANALYSIS_POLL_SEC = self.original_analysis_poll_sec
        app.ANALYSIS_MAX_TWEETS_HARD = self.original_analysis_max_tweets_hard
        app.ANALYSIS_MAX_CHARS = self.original_analysis_max_chars
        app.ANALYSIS_TIMEOUT_SEC = self.original_analysis_timeout_sec
        app.ANALYSIS_TRIGGER_MIN_TWEETS = self.original_analysis_trigger_min_tweets
        app.ANALYSIS_TRIGGER_MIN_CHARS = self.original_analysis_trigger_min_chars
        app.DEFAULT_RUN_ROUNDS = self.original_default_run_rounds
        app.DEFAULT_SCROLL_LINES = self.original_default_scroll_lines
        app.DEFAULT_SCROLL_TICK_PX = self.original_default_scroll_tick_px
        app.DEFAULT_AFTER_OPEN_DELAY_SEC = self.original_default_after_open_delay_sec
        app.DEFAULT_CLOSE_TASK_TIMEOUT_SEC = self.original_default_close_task_timeout_sec
        app.DEFAULT_CAPTURE_TASK_TIMEOUT_SEC = self.original_default_capture_task_timeout_sec
        app.SCHEDULE_INTERVAL_SEC_DEFAULT = self.original_schedule_interval_sec_default
        app.OPENAI_BASEURL = self.original_openai_baseurl
        app.OPENAI_MODEL = self.original_openai_model
        app.OPENAI_KEY = self.original_openai_key
        app.TELEGRAM_CHAT_ID = self.original_telegram_chat_id
        app.TELEGRAM_BOT_TOKEN = self.original_telegram_bot_token
        app._get_agent_ws_status = self.original_get_agent_ws_status
        app.execute_run_sequence = self.original_execute_run_sequence_flow
        app._analysis_schedule_state.interval_sec = self.original_analysis_poll_sec
        app._schedule_stop.set()
        app._load_openai_provider_catalog_from_store([])
        try:
            os.remove(self.db_path)
        except FileNotFoundError:
            pass
        try:
            os.remove(self.analysis_path)
        except FileNotFoundError:
            pass
        try:
            os.remove(self.settings_path)
        except FileNotFoundError:
            pass
        try:
            os.remove(str(self.airdrop_publish_path))
        except FileNotFoundError:
            pass

    def test_upload_persists_collection_run_id(self) -> None:
        app._ensure_analysis_schedule_started = lambda: None
        app.clean_primary_column_html = lambda html: html
        app.extract_tweet_rows_from_cleaned_html = lambda html: [
            {
                'tweet_id': '3001',
                'handle': 'tester',
                'tweet_datetime': '',
                'url': 'https://x.com/tester/status/3001',
                'content': 'hello world',
                'content_html': '<span>hello world</span>',
            }
        ]

        response = self.client.post(
            '/upload?collectionRunId=route-run-1',
            json={
                'metadata': {'url': 'https://x.com/home', 'title': 'X Home'},
                'htmlChunks': ['<div>chunk</div>'],
                'chunkCount': 1,
                'totalLength': len('<div>chunk</div>'),
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['tweetsInserted'], 1)

        import sqlite3

        with sqlite3.connect(app.DB_PATH) as conn:
            row = conn.execute(
                'SELECT collection_run_id FROM ingest_batches ORDER BY id DESC LIMIT 1'
            ).fetchone()
        self.assertEqual(row[0], 'route-run-1')

    def test_run_sequence_now_returns_bumped_next_due(self) -> None:
        app._execute_run_sequence = lambda body: ({'ok': True, 'analysisStatus': 'pending'}, 200)
        app._run_sequence_schedule_state.thread = _FakeAliveThread()
        app._run_sequence_schedule_state.interval_sec = 120
        app._run_sequence_schedule_state.next_due_unix = 100.0
        app._run_sequence_schedule_state.last_run_at_iso = '2026-04-26T10:00:00Z'

        response = self.client.post('/run-sequence/now', json={'rounds': 1})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['lastRunSequenceAt'], '2026-04-26T10:00:00Z')
        self.assertIsNotNone(payload['nextScheduledRunAt'])
        self.assertGreater(app._run_sequence_schedule_state.next_due_unix, 100.0)

    def test_merge_run_sequence_request_uses_template_then_overrides(self) -> None:
        app._run_sequence_schedule_state.template_body = {
            'rounds': 2,
            'scrollLines': 5,
            'scrollMode': 'plugin',
            'scrollTickPx': 60,
        }
        merged_empty = app._merge_run_sequence_request_with_schedule_template({})
        self.assertEqual(merged_empty['rounds'], 2)
        self.assertEqual(merged_empty['scrollLines'], 5)
        self.assertEqual(merged_empty['scrollMode'], 'plugin')
        merged_partial = app._merge_run_sequence_request_with_schedule_template({'rounds': 9})
        self.assertEqual(merged_partial['rounds'], 9)
        self.assertEqual(merged_partial['scrollLines'], 5)
        merged_strip = app._merge_run_sequence_request_with_schedule_template(
            {'intervalSec': 180, 'rounds': 1},
        )
        self.assertNotIn('intervalSec', merged_strip)
        self.assertEqual(merged_strip['rounds'], 1)

    def test_merge_schedule_start_template_body_preserves_existing(self) -> None:
        app._run_sequence_schedule_state.template_body = {'rounds': 11, 'scrollLines': 22, 'scrollMode': 'plugin'}
        merged = app._merge_schedule_start_template_body(
            {'intervalSec': 300, 'immediateFirstRun': False, 'scrollTickPx': 99},
        )
        self.assertEqual(merged['rounds'], 11)
        self.assertEqual(merged['scrollLines'], 22)
        self.assertEqual(merged['scrollTickPx'], 99)

    def test_schedule_patch_params_when_stopped_persists(self) -> None:
        app._get_agent_ws_status = lambda: {'connected': True}
        app._run_sequence_schedule_state.enabled = False
        app._run_sequence_schedule_state.thread = None
        app._run_sequence_schedule_state.interval_sec = 900
        app._run_sequence_schedule_state.template_body = {'rounds': 4, 'scrollMode': 'plugin'}
        app._run_sequence_schedule_state.last_immediate = False

        response = self.client.patch(
            '/schedule/run-sequence/params',
            json={'intervalSec': 1200, 'rounds': 6, 'immediateFirstRun': True, 'scrollMode': 'plugin'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(app._run_sequence_schedule_state.interval_sec, 1200)
        self.assertEqual(app._run_sequence_schedule_state.template_body.get('rounds'), 6)
        self.assertTrue(app._run_sequence_schedule_state.last_immediate)
        stored = app.load_settings(app.SETTINGS_DB_PATH)['run_sequence_schedule']
        self.assertFalse(stored['enabled'])
        self.assertEqual(stored['intervalSec'], 1200)
        self.assertTrue(stored['immediateFirstRun'])
        self.assertEqual(stored['templateBody']['rounds'], 6)

    def test_schedule_start_merges_with_existing_template_body(self) -> None:
        app._require_agent_connected = lambda: None
        app.threading.Thread = _FakeScheduleThread
        app._run_sequence_schedule_state.template_body = {
            'rounds': 11,
            'scrollLines': 22,
            'scrollMode': 'plugin',
        }

        response = self.client.post(
            '/schedule/run-sequence/start',
            json={'intervalSec': 600, 'immediateFirstRun': False, 'scrollTickPx': 77, 'scrollMode': 'plugin'},
        )

        self.assertEqual(response.status_code, 200)
        tb = app._run_sequence_schedule_state.template_body
        self.assertEqual(tb.get('rounds'), 11)
        self.assertEqual(tb.get('scrollLines'), 22)
        self.assertEqual(tb.get('scrollTickPx'), 77)

    def test_schedule_status_marks_collecting_when_run_lock_held(self) -> None:
        app._run_sequence_schedule_state.thread = _FakeAliveThread()
        app._run_sequence_schedule_state.is_collecting = False
        app._run_sequence_schedule_state.next_due_unix = 123.0
        app._get_agent_ws_status = lambda: {'connected': True}

        app._run_sequence_lock.acquire()
        try:
            response = self.client.get('/schedule/run-sequence/status')
        finally:
            app._run_sequence_lock.release()

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['running'])
        self.assertTrue(payload['isCollecting'])

    def test_schedule_start_returns_template_body_and_next_due(self) -> None:
        app._require_agent_connected = lambda: None
        app.threading.Thread = _FakeScheduleThread

        response = self.client.post(
            '/schedule/run-sequence/start',
            json={'intervalSec': 180, 'immediateFirstRun': True, 'rounds': 3, 'scrollLines': 8},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['intervalSec'], 180)
        self.assertTrue(payload['immediateFirstRun'])
        self.assertEqual(payload['templateBody'], {'rounds': 3, 'scrollLines': 8})
        self.assertIsNotNone(payload['nextScheduledRunAt'])
        self.assertTrue(app._run_sequence_schedule_state.thread.is_alive())

    def test_schedule_start_persists_schedule_payload(self) -> None:
        app._require_agent_connected = lambda: None
        app.threading.Thread = _FakeScheduleThread

        response = self.client.post(
            '/schedule/run-sequence/start',
            json={
                'intervalSec': 900,
                'immediateFirstRun': False,
                'rounds': 12,
                'scrollMode': 'plugin',
                'scrollTickPx': 88,
            },
        )

        self.assertEqual(response.status_code, 200)
        stored = app.load_settings(app.SETTINGS_DB_PATH)
        schedule = stored['run_sequence_schedule']
        self.assertTrue(schedule['enabled'])
        self.assertEqual(schedule['intervalSec'], 900)
        self.assertEqual(schedule['templateBody']['rounds'], 12)
        self.assertEqual(schedule['templateBody']['scrollMode'], 'plugin')
        self.assertEqual(schedule['templateBody']['scrollTickPx'], 88)

    def test_restore_schedule_runs_immediately_within_grace_window(self) -> None:
        app.threading.Thread = _FakeScheduleThread
        original_time_time = app.time.time
        try:
            app._ensure_settings_db_schema()
            app.save_settings(
                app.SETTINGS_DB_PATH,
                {
                    'run_sequence_schedule': {
                        'enabled': True,
                        'intervalSec': 900,
                        'immediateFirstRun': False,
                        'templateBody': {'rounds': 5, 'scrollMode': 'plugin'},
                        'nextDueUnix': 100.0,
                        'lastRunAt': '',
                        'lastError': '',
                    }
                },
                updated_at='2026-04-27T00:00:00Z',
            )
            app.time.time = lambda: 107.0

            restored = app._restore_run_sequence_schedule_from_store()

            self.assertTrue(restored)
            self.assertTrue(app._run_sequence_schedule_state.thread.is_alive())
            self.assertTrue(app._run_sequence_schedule_state.enabled)
            self.assertEqual(app._run_sequence_schedule_state.template_body['rounds'], 5)
            self.assertEqual(app._run_sequence_schedule_state.next_due_unix, 107.0)
        finally:
            app.time.time = original_time_time

    def test_restore_schedule_hydrates_params_when_stopped_in_store(self) -> None:
        """停止后 enabled=false 持久化：重启进程时应仍恢复 templateBody 等供手动 run-sequence 合并。"""
        app._ensure_settings_db_schema()
        app.save_settings(
            app.SETTINGS_DB_PATH,
            {
                'run_sequence_schedule': {
                    'enabled': False,
                    'intervalSec': 1200,
                    'immediateFirstRun': True,
                    'templateBody': {'rounds': 7, 'scrollMode': 'plugin', 'scrollLines': 40},
                    'nextDueUnix': 0.0,
                    'lastRunAt': '2026-04-27T12:00:00Z',
                    'lastError': 'prior err',
                }
            },
            updated_at='2026-04-27T00:00:00Z',
        )
        app._run_sequence_schedule_state.template_body = {}
        app._run_sequence_schedule_state.interval_sec = 900

        restored = app._restore_run_sequence_schedule_from_store()

        self.assertTrue(restored)
        self.assertFalse(app._run_sequence_schedule_state.enabled)
        self.assertEqual(app._run_sequence_schedule_state.interval_sec, 1200)
        self.assertEqual(app._run_sequence_schedule_state.template_body.get('rounds'), 7)
        self.assertEqual(app._run_sequence_schedule_state.template_body.get('scrollLines'), 40)
        self.assertTrue(app._run_sequence_schedule_state.last_immediate)
        self.assertEqual(app._run_sequence_schedule_state.last_run_at_iso, '2026-04-27T12:00:00Z')
        self.assertEqual(app._run_sequence_schedule_state.last_error, 'prior err')
        self.assertEqual(app._run_sequence_schedule_state.next_due_unix, 0.0)
        thread = app._run_sequence_schedule_state.thread
        self.assertFalse(thread is not None and thread.is_alive())

    def test_schedule_page_renders(self) -> None:
        response = self.client.get('/schedule')

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('run-sequence 定时任务', body)
        self.assertIn('btnSaveSchedule', body)
        self.assertIn('btnRunNow', body)
        self.assertIn('id="runtimeSettingsForm"', body)
        self.assertIn('持久化运行参数', body)

    def test_home_page_renders(self) -> None:
        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('x-agent 数据库浏览', body)
        self.assertIn('handle', body)

    def test_airdrop_publish_saved_get_and_save_draft(self) -> None:
        r = self.client.get('/analysis/publish/airdrop-saved?analysis_run_id=99')
        self.assertEqual(r.status_code, 200)
        js = r.get_json()
        self.assertTrue(js['ok'])
        self.assertIsNone(js.get('rank'))
        w = self.client.post(
            '/analysis/publish/airdrop-save-draft',
            json={
                'analysisRunId': 42,
                'draft': {'main_tweet': '你好', 'thread': ['第二段'], 'hashtags_line': '#Airdrop'},
            },
        )
        self.assertEqual(w.status_code, 200)
        g = self.client.get('/analysis/publish/airdrop-saved?analysis_run_id=42')
        self.assertEqual(g.status_code, 200)
        self.assertEqual(g.get_json().get('draft', {}).get('main_tweet'), '你好')

    def test_airdrop_publish_save_draft_preserves_variants(self) -> None:
        payload = {
            'analysisRunId': 43,
            'draft': {
                'full_text': '选中的版本',
                'variants': [
                    {
                        'style': '短句观点型',
                        'main_tweet': '选中的版本',
                        'thread': [],
                        'hashtags_line': '#Airdrop',
                        'ai_taste_score': 2,
                    }
                ],
                'selected_variant_index': 0,
            },
        }
        w = self.client.post('/analysis/publish/airdrop-save-draft', json=payload)
        self.assertEqual(w.status_code, 200)
        g = self.client.get('/analysis/publish/airdrop-saved?analysis_run_id=43')
        self.assertEqual(g.status_code, 200)
        draft = g.get_json().get('draft', {})
        self.assertEqual(draft.get('full_text'), '选中的版本')
        self.assertEqual(draft.get('selected_variant_index'), 0)
        self.assertEqual(draft.get('variants', [])[0].get('style'), '短句观点型')

    def test_airdrop_mark_posted_and_posted_map(self) -> None:
        m = self.client.post(
            '/analysis/publish/airdrop-mark-posted',
            json={'analysisRunId': 77},
        )
        self.assertEqual(m.status_code, 200)
        mj = m.get_json()
        self.assertTrue(mj['ok'])
        self.assertIn('postedToXAt', mj)
        self.assertTrue(mj['postedToXAt'])
        g = self.client.get('/analysis/publish/airdrop-saved?analysis_run_id=77')
        self.assertEqual(g.status_code, 200)
        self.assertEqual(g.get_json().get('postedToXAt'), mj['postedToXAt'])
        mp = self.client.get('/analysis/publish/airdrop-posted-map?run_ids=77,78')
        self.assertEqual(mp.status_code, 200)
        pm = mp.get_json().get('postedMap') or {}
        self.assertIn('77', pm)
        self.assertNotIn('78', pm)
        app._ensure_analysis_schedule_started = lambda: None
        try:
            os.remove(self.analysis_path)
        except FileNotFoundError:
            pass

        response = self.client.get('/analysis')

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('分析结果', body)
        self.assertIn('分析数据库尚不存在', body)

    def test_analysis_page_shows_llm_setup_hint_when_not_configured(self) -> None:
        app._ensure_analysis_schedule_started = lambda: None
        app.OPENAI_KEY = ''
        app._load_openai_provider_catalog_from_store([])
        try:
            response = self.client.get('/analysis')
        finally:
            app.OPENAI_KEY = self.original_openai_key
            app._load_openai_provider_catalog_from_store([])

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn('尚未配置可用的 LLM', body)
        self.assertIn('/settings#settings-llm', body)

    def test_settings_page_and_runtime_update(self) -> None:
        response = self.client.get('/settings')

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn('id="runtimeSettingsForm"', body)
        self.assertIn('LLM 大模型配置', body)
        self.assertIn('serverSettingsForm', body)
        self.assertIn('upload_endpoint', body)
        self.assertNotIn('analysis_poll_sec', body)
        self.assertNotIn('id="llmSettingsForm"', body)
        self.assertIn('telegram_bot_token', body)
        self.assertIn('oaCatalogSection', body)
        self.assertIn('oaBtnAddGateway', body)

        update_response = self.client.post(
            '/settings/runtime',
            json={
                'analysis_poll_sec': 321,
                'analysis_trigger_min_tweets': 33,
                'default_run_rounds': 8,
            },
        )

        self.assertEqual(update_response.status_code, 200)
        payload = update_response.get_json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['current']['analysis_poll_sec'], 321)
        self.assertEqual(payload['current']['analysis_trigger_min_tweets'], 33)
        self.assertEqual(payload['current']['default_run_rounds'], 8)

        status_response = self.client.get('/settings/runtime')
        status_payload = status_response.get_json()
        self.assertEqual(status_payload['settings']['analysis_poll_sec'], 321)

    def test_integration_settings_mask_sensitive_values(self) -> None:
        app.OPENAI_KEY = 'openai-secret-before'
        app.TELEGRAM_BOT_TOKEN = 'telegram-secret-before'
        app.OPENAI_BASEURL = 'https://example.com/v1'
        app.OPENAI_MODEL = 'model-before'
        app.TELEGRAM_CHAT_ID = 'chat-before'

        response = self.client.get('/settings/integrations')
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        settings = payload['settings']
        self.assertIn('openaiCatalog', payload)
        self.assertEqual(payload['openaiCatalog']['items'], [])
        self.assertIn('openaiActive', payload)
        self.assertEqual(settings['openai_key']['value'], '***')
        self.assertEqual(settings['telegram_bot_token']['value'], '***')
        self.assertTrue(settings['openai_key']['configured'])
        self.assertTrue(settings['telegram_bot_token']['configured'])

        keep_masked_response = self.client.post(
            '/settings/integrations',
            json={
                'telegram_bot_token': '***',
            },
        )
        self.assertEqual(keep_masked_response.status_code, 200)
        self.assertEqual(app.OPENAI_KEY, 'openai-secret-before')
        self.assertEqual(app.TELEGRAM_BOT_TOKEN, 'telegram-secret-before')
        self.assertEqual(app.OPENAI_MODEL, 'model-before')

        update_sensitive_response = self.client.post(
            '/settings/integrations',
            json={
                'telegram_bot_token': 'telegram-secret-after',
                'telegram_chat_id': 'chat-after',
            },
        )
        self.assertEqual(update_sensitive_response.status_code, 200)
        self.assertEqual(app.OPENAI_KEY, 'openai-secret-before')
        self.assertEqual(app.TELEGRAM_BOT_TOKEN, 'telegram-secret-after')
        self.assertEqual(app.TELEGRAM_CHAT_ID, 'chat-after')

        response_text = update_sensitive_response.get_data(as_text=True)
        self.assertNotIn('telegram-secret-after', response_text)

    def test_runtime_settings_propagate_to_run_sequence(self) -> None:
        captured = {}

        def fake_execute_run_sequence(
            config,
            *,
            create_task,
            wait_task_done,
            open_new_chrome_home,
            sleep,
            maybe_trigger_analysis,
            set_last_run_at_iso,
            now_iso,
        ):
            captured['config'] = config
            return ({'ok': True, 'config': {'rounds': config.rounds}}, 200)

        app._get_agent_ws_status = lambda: {'connected': True}
        app.execute_run_sequence = fake_execute_run_sequence
        app._require_agent_connected = lambda: None
        app.threading.Thread = _FakeScheduleThread

        update_response = self.client.post(
            '/settings/runtime',
            json={
                'analysis_max_tweets_hard': 77,
                'analysis_max_chars': 43210,
                'default_run_rounds': 6,
                'default_scroll_lines': 44,
                'default_scroll_tick_px': 88,
                'default_after_open_delay_sec': 7,
                'default_close_task_timeout_sec': 111,
                'default_capture_task_timeout_sec': 222,
                'schedule_interval_sec_default': 660,
            },
        )

        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(app.ANALYSIS_MAX_TWEETS_HARD, 77)
        self.assertEqual(app.ANALYSIS_MAX_CHARS, 43210)

        payload, status = app._execute_run_sequence({})

        self.assertEqual(status, 200)
        self.assertTrue(payload['ok'])
        self.assertEqual(captured['config'].rounds, 6)
        self.assertEqual(captured['config'].scroll_lines, 44)
        self.assertEqual(captured['config'].scroll_tick_px, 88)
        self.assertEqual(captured['config'].after_open, 7)
        self.assertEqual(captured['config'].close_timeout, 111)
        self.assertEqual(captured['config'].capture_timeout, 222)

        start_response = self.client.post('/schedule/run-sequence/start', json={})
        start_payload = start_response.get_json()

        self.assertEqual(start_response.status_code, 200)
        self.assertTrue(start_payload['ok'])
        self.assertEqual(start_payload['intervalSec'], 660)

        schedule_page = self.client.get('/schedule')
        self.assertEqual(schedule_page.status_code, 200)
        self.assertIn('placeholder="11"', schedule_page.get_data(as_text=True))

    def test_integration_get_includes_openai_catalog_payload(self) -> None:
        r = self.client.get('/settings/integrations')
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertIn('openaiCatalog', j)
        self.assertIn('items', j['openaiCatalog'])
        self.assertIn('openaiActive', j)

    def test_openai_catalog_rejects_duplicate_base_and_key(self) -> None:
        from unittest.mock import patch

        app._load_openai_provider_catalog_from_store([])
        with patch.object(app, 'fetch_openai_compatible_model_ids', return_value=['m1']):
            r1 = self.client.post(
                '/settings/integrations/openai/catalog',
                json={'baseurl': 'https://dup.example/v1', 'key': 'samekey'},
            )
            self.assertEqual(r1.status_code, 200, r1.get_json())
            r2 = self.client.post(
                '/settings/integrations/openai/catalog',
                json={'baseurl': 'https://dup.example', 'key': 'samekey'},
            )
        self.assertEqual(r2.status_code, 409)

    def test_openai_catalog_active_updates_model_and_credentials(self) -> None:
        from unittest.mock import patch

        app._load_openai_provider_catalog_from_store([])
        with patch.object(app, 'fetch_openai_compatible_model_ids', return_value=['alpha', 'beta']):
            r1 = self.client.post(
                '/settings/integrations/openai/catalog',
                json={'baseurl': 'https://gate.test', 'key': 'secret-key'},
            )
        self.assertEqual(r1.status_code, 200, r1.get_json())
        pid = r1.get_json()['entry']['id']
        r2 = self.client.post(
            '/settings/integrations/openai/active',
            json={'providerId': pid, 'model': 'beta'},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(app.OPENAI_MODEL, 'beta')
        self.assertEqual(app.OPENAI_BASEURL, 'https://gate.test')
        self.assertEqual(app.OPENAI_KEY, 'secret-key')

    def test_openai_test_model_endpoint(self) -> None:
        from unittest.mock import patch

        app._load_openai_provider_catalog_from_store([])
        with patch.object(app, 'fetch_openai_compatible_model_ids', return_value=['alpha', 'beta']):
            r1 = self.client.post(
                '/settings/integrations/openai/catalog',
                json={'baseurl': 'https://gate.test', 'key': 'secret-key'},
            )
        pid = r1.get_json()['entry']['id']
        with patch.object(app, 'ping_openai_compatible_chat_client', return_value='pong'):
            r2 = self.client.post(
                '/settings/integrations/openai/test-model',
                json={'providerId': pid, 'model': 'beta'},
            )
        self.assertEqual(r2.status_code, 200, r2.get_json())
        j = r2.get_json()
        self.assertTrue(j['ok'])
        self.assertIn('pong', j['snippet'])

    def test_openai_catalog_refresh_reconciles_active_model(self) -> None:
        from unittest.mock import patch

        app._load_openai_provider_catalog_from_store([])
        with patch.object(app, 'fetch_openai_compatible_model_ids', return_value=['alpha', 'beta']):
            r1 = self.client.post(
                '/settings/integrations/openai/catalog',
                json={'baseurl': 'https://gate.test', 'key': 'secret-key'},
            )
        pid = r1.get_json()['entry']['id']
        self.client.post('/settings/integrations/openai/active', json={'providerId': pid, 'model': 'beta'})
        self.assertEqual(app.OPENAI_MODEL, 'beta')

        with patch.object(app, 'fetch_openai_compatible_model_ids', return_value=['gamma']):
            r2 = self.client.post(f'/settings/integrations/openai/catalog/{pid}/refresh-models')

        self.assertEqual(r2.status_code, 200, r2.get_json())
        self.assertEqual(app.OPENAI_MODEL, 'gamma')
        self.assertEqual(r2.get_json()['openaiActive']['model'], 'gamma')

    def test_http_error_log_masks_sensitive_request_and_response_fields(self) -> None:
        body = '{"key":"secret-key","telegram_bot_token":"bot-token","nested":{"apiKey":"nested-key"}}'
        with app.app.test_request_context('/settings/integrations/openai/catalog', method='POST', data=body):
            masked_request = app._http_error_log_request_body()
            response = app.Response('{"ok": false, "error": "Authorization: Bearer abc.secret.token"}')
            masked_response = app._http_error_log_response_body(response)

        self.assertNotIn('secret-key', masked_request)
        self.assertNotIn('bot-token', masked_request)
        self.assertNotIn('nested-key', masked_request)
        self.assertNotIn('abc.secret.token', masked_response)
        self.assertIn('***', masked_request)
        self.assertIn('***', masked_response)

    def test_unsafe_local_api_rejects_cross_site_origin(self) -> None:
        response = self.client.post(
            '/settings/integrations/openai/catalog',
            json={'baseurl': 'https://gate.test', 'key': 'secret-key'},
            headers={'Origin': 'https://evil.example'},
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.get_json()['ok'])

    def test_unsafe_local_api_allows_same_origin(self) -> None:
        from unittest.mock import patch

        with patch.object(app, 'fetch_openai_compatible_model_ids', return_value=['m1']):
            response = self.client.post(
                '/settings/integrations/openai/catalog',
                json={'baseurl': 'https://gate.test', 'key': 'secret-key'},
                headers={'Origin': 'http://localhost'},
            )

        self.assertEqual(response.status_code, 200, response.get_json())


if __name__ == '__main__':
    unittest.main()