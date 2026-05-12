import unittest

from x_agent.run_sequence_runtime import build_run_sequence_config, execute_run_sequence


class RunSequenceRuntimeTest(unittest.TestCase):
    def test_build_run_sequence_config_normalizes_plugin_scroll(self) -> None:
        config = build_run_sequence_config(
            {"scrollMode": "plugin", "rounds": 2, "scrollLines": 5},
            default_upload_endpoint="http://localhost/upload",
            default_run_rounds=10,
            max_run_rounds=50,
            default_scroll_lines=100,
            max_scroll_lines=10000,
            default_after_open_delay_sec=3,
            max_after_open_delay_sec=120,
            default_close_task_timeout_sec=90,
            default_capture_task_timeout_sec=120,
            max_task_timeout_sec=600,
            default_scroll_tick_px=72,
            bound_int=lambda raw, default, *, min_v, max_v: max(min_v, min(max_v, default if raw is None else int(raw))),
            append_query_params=lambda url, params: url + "?collectionRunId=" + params["collectionRunId"],
            now_ms=lambda: 123,
        )
        self.assertEqual(config.collection_run_id, "runseq-123")
        self.assertIn("collectionRunId=runseq-123", config.upload_endpoint_for_run)

    def test_execute_run_sequence_plugin_scroll_success(self) -> None:
        created_tasks = []
        last_run_at = []
        trigger_calls = []
        config = build_run_sequence_config(
            {"rounds": 1, "scrollMode": "plugin"},
            default_upload_endpoint="http://localhost/upload",
            default_run_rounds=10,
            max_run_rounds=50,
            default_scroll_lines=100,
            max_scroll_lines=10000,
            default_after_open_delay_sec=0,
            max_after_open_delay_sec=120,
            default_close_task_timeout_sec=90,
            default_capture_task_timeout_sec=120,
            max_task_timeout_sec=600,
            default_scroll_tick_px=72,
            bound_int=lambda raw, default, *, min_v, max_v: max(min_v, min(max_v, default if raw is None else int(raw))),
            append_query_params=lambda url, params: url + "?collectionRunId=" + params["collectionRunId"],
            now_ms=lambda: 456,
        )

        def fake_create_task(task_type, payload):
            task = {"id": len(created_tasks) + 1, "type": task_type, **payload}
            created_tasks.append(task)
            return task

        payload, status = execute_run_sequence(
            config,
            create_task=fake_create_task,
            wait_task_done=lambda task_id, timeout_seconds: {"ok": True, "taskId": task_id, "timeout": timeout_seconds},
            open_new_chrome_home=lambda: None,
            sleep=lambda seconds: None,
            maybe_trigger_analysis=lambda *args, **kwargs: (
                trigger_calls.append({"args": args, "kwargs": kwargs}) or {"dispatchStarted": True}
            ),
            set_last_run_at_iso=lambda value: last_run_at.append(value),
            now_iso=lambda: "2026-04-26T10:00:00Z",
        )

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["config"]["scrollMode"], "plugin")
        self.assertEqual(
            [task["type"] for task in created_tasks],
            ["close_tabs", "switch_source_tab", "capture", "scroll", "switch_source_tab", "capture", "scroll"],
        )
        self.assertEqual(created_tasks[1]["selector"].endswith(":nth-child(1)>div"), True)
        self.assertEqual(created_tasks[1]["expectListChange"], False)
        self.assertEqual(created_tasks[4]["selector"].endswith(":nth-child(2)>div"), True)
        self.assertEqual(created_tasks[4]["expectListChange"], True)
        self.assertEqual(last_run_at, ["2026-04-26T10:00:00Z"])
        self.assertEqual(len(trigger_calls), 1)
        self.assertFalse(trigger_calls[0]["kwargs"].get("allow_during_collection", False))

    def test_execute_run_sequence_returns_partial_results_on_failure(self) -> None:
        config = build_run_sequence_config(
            {"rounds": 1},
            default_upload_endpoint="http://localhost/upload",
            default_run_rounds=10,
            max_run_rounds=50,
            default_scroll_lines=100,
            max_scroll_lines=10000,
            default_after_open_delay_sec=0,
            max_after_open_delay_sec=120,
            default_close_task_timeout_sec=90,
            default_capture_task_timeout_sec=120,
            max_task_timeout_sec=600,
            default_scroll_tick_px=72,
            bound_int=lambda raw, default, *, min_v, max_v: max(min_v, min(max_v, default if raw is None else int(raw))),
            append_query_params=lambda url, params: url,
            now_ms=lambda: 789,
        )

        counter = {"value": 0}

        def fake_create_task(task_type, payload):
            counter["value"] += 1
            return {"id": counter["value"], "type": task_type, **payload}

        payload, status = execute_run_sequence(
            config,
            create_task=fake_create_task,
            wait_task_done=lambda task_id, timeout_seconds: (_ for _ in ()).throw(RuntimeError("capture failed")) if task_id == 3 else {"ok": True},
            open_new_chrome_home=lambda: None,
            sleep=lambda seconds: None,
            maybe_trigger_analysis=lambda *args, **kwargs: {},
            set_last_run_at_iso=lambda value: None,
            now_iso=lambda: "2026-04-26T10:00:00Z",
        )

        self.assertEqual(status, 500)
        self.assertFalse(payload["ok"])
        self.assertGreaterEqual(len(payload["results"]), 3)


    def test_execute_run_sequence_two_rounds_plugin_scroll(self) -> None:
        """With rounds=2, both tab switches happen OUTSIDE the loop:
        close_tabs → switch(1) → capture+scroll×2 → switch(2) → capture+scroll×2
        """
        created_tasks = []
        config = build_run_sequence_config(
            {"rounds": 2, "scrollMode": "plugin"},
            default_upload_endpoint="http://localhost/upload",
            default_run_rounds=10,
            max_run_rounds=50,
            default_scroll_lines=100,
            max_scroll_lines=10000,
            default_after_open_delay_sec=0,
            max_after_open_delay_sec=120,
            default_close_task_timeout_sec=90,
            default_capture_task_timeout_sec=120,
            max_task_timeout_sec=600,
            default_scroll_tick_px=72,
            bound_int=lambda raw, default, *, min_v, max_v: max(min_v, min(max_v, default if raw is None else int(raw))),
            append_query_params=lambda url, params: url + "?collectionRunId=" + params["collectionRunId"],
            now_ms=lambda: 999,
        )

        def fake_create_task(task_type, payload):
            task = {"id": len(created_tasks) + 1, "type": task_type, **payload}
            created_tasks.append(task)
            return task

        payload, status = execute_run_sequence(
            config,
            create_task=fake_create_task,
            wait_task_done=lambda task_id, timeout_seconds: {"ok": True},
            open_new_chrome_home=lambda: None,
            sleep=lambda seconds: None,
            maybe_trigger_analysis=lambda *args, **kwargs: {},
            set_last_run_at_iso=lambda value: None,
            now_iso=lambda: "2026-04-27T00:00:00Z",
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            [t["type"] for t in created_tasks],
            ["close_tabs", "switch_source_tab", "capture", "scroll", "capture", "scroll", "switch_source_tab", "capture", "scroll", "capture", "scroll"],
        )
        # First switch → source 1, no list-change wait
        self.assertTrue(created_tasks[1]["selector"].endswith(":nth-child(1)>div"))
        self.assertFalse(created_tasks[1]["expectListChange"])
        # Second switch → source 2, wait for list-change
        self.assertTrue(created_tasks[6]["selector"].endswith(":nth-child(2)>div"))
        self.assertTrue(created_tasks[6]["expectListChange"])


if __name__ == '__main__':
    unittest.main()