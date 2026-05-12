import threading
import unittest

from x_agent.agent_runtime import AgentRuntimeState, clear_agent_connection, create_task, dispatch_task_to_agent, flush_pending_task_to_agent, get_agent_ws_status, pop_pending_task, save_task_result, set_agent_connection, wait_task_done


class _FakeWs:
    def __init__(self) -> None:
        self.messages = []

    def send(self, payload: str) -> None:
        self.messages.append(payload)


class AgentRuntimeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = AgentRuntimeState()
        self.task_lock = threading.Lock()
        self.agent_lock = threading.Lock()
        self.send_lock = threading.Lock()

    def test_create_task_queues_when_dispatch_fails(self) -> None:
        task = create_task(
            self.state,
            task_lock=self.task_lock,
            task_type="capture",
            payload={"uploadEndpoint": "http://localhost/upload"},
            now_ms=lambda: 123,
            dispatch_task_to_agent=lambda queued_task: False,
        )
        self.assertEqual(task["id"], 123)
        self.assertEqual(self.state.pending_task["type"], "capture")

    def test_dispatch_task_to_agent_sends_over_websocket(self) -> None:
        ws = _FakeWs()
        set_agent_connection(
            self.state,
            agent_ws_lock=self.agent_lock,
            ws=ws,
            connection_id="abc",
            now_iso="2026-04-26T10:00:00Z",
            now_unix=100.0,
        )
        dispatched = dispatch_task_to_agent(
            self.state,
            agent_ws_lock=self.agent_lock,
            agent_ws_send_lock=self.send_lock,
            task={"id": 1, "type": "capture"},
            clear_agent_connection=lambda connection_id, message: None,
        )
        self.assertTrue(dispatched)
        self.assertEqual(len(ws.messages), 1)

    def test_flush_pending_task_clears_queue_after_dispatch(self) -> None:
        self.state.pending_task = {"id": 1, "type": "capture"}
        flushed = []
        flush_pending_task_to_agent(
            self.state,
            task_lock=self.task_lock,
            dispatch_task_to_agent=lambda task: flushed.append(task) or True,
        )
        self.assertEqual(flushed[0]["id"], 1)
        self.assertIsNone(self.state.pending_task)

    def test_get_agent_ws_status_reports_staleness(self) -> None:
        ws = _FakeWs()
        set_agent_connection(
            self.state,
            agent_ws_lock=self.agent_lock,
            ws=ws,
            connection_id="abc",
            now_iso="2026-04-26T10:00:00Z",
            now_unix=100.0,
        )
        status = get_agent_ws_status(
            self.state,
            agent_ws_lock=self.agent_lock,
            stale_after_sec=45,
            heartbeat_interval_sec=15,
            now_unix=200.0,
            format_datetime_local=lambda raw: raw or "—",
        )
        self.assertFalse(status["connected"])

    def test_wait_task_done_returns_saved_result(self) -> None:
        save_task_result(self.state, task_lock=self.task_lock, task_id=8, result={"ok": True})
        result = wait_task_done(
            self.state,
            task_lock=self.task_lock,
            task_id=8,
            timeout_seconds=1,
            task_type="capture",
            sleep=lambda seconds: None,
            now_unix=lambda: 0.0,
        )
        self.assertEqual(result, {"ok": True})


if __name__ == '__main__':
    unittest.main()