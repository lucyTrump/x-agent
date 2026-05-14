import threading
import unittest

from x_agent.run_sequence_schedule import AnalysisScheduleState, RunSequenceScheduleState
from x_agent.schedule_runtime import run_analysis_schedule_loop, run_run_sequence_schedule_loop


class _StopAfterFirstWait:
    def __init__(self) -> None:
        self.wait_calls = []
        self._set = False

    def is_set(self) -> bool:
        return self._set

    def set(self) -> None:
        self._set = True

    def wait(self, timeout=None) -> bool:
        self.wait_calls.append(timeout)
        self._set = True
        return True


class ScheduleRuntimeTest(unittest.TestCase):
    def test_run_analysis_schedule_loop_triggers_and_updates_due(self) -> None:
        stop = _StopAfterFirstWait()
        lock = threading.Lock()
        state = AnalysisScheduleState(next_due_unix=0.0)
        calls = []

        run_analysis_schedule_loop(
            schedule_stop=stop,
            schedule_lock=lock,
            schedule_state=state,
            poll_sec=30,
            maybe_trigger_analysis=lambda source: calls.append(source),
            now_unix=lambda: 100.0,
        )

        self.assertEqual(calls, ["scheduler"])
        self.assertEqual(state.next_due_unix, 130.0)
        self.assertEqual(stop.wait_calls, [30.0])

    def test_run_sequence_schedule_loop_stops_after_first_failed_immediate_run(self) -> None:
        stop = threading.Event()
        lock = threading.Lock()
        state = RunSequenceScheduleState(next_due_unix=25.0)
        state.template_body = {"rounds": 1}
        logs = []
        executions = []

        run_run_sequence_schedule_loop(
            schedule_stop=stop,
            schedule_lock=lock,
            schedule_state=state,
            interval_sec=60,
            immediate_first=True,
            execute_run_sequence=lambda payload: executions.append(payload) or ({"ok": False, "error": "boom"}, 500),
            resolve_next_due=lambda now, interval_sec: now + interval_sec,
            sleep=lambda seconds: None,
            now_unix=lambda: 100.0,
            log_info=lambda message: logs.append(message),
            now_local_text=lambda: "2026-04-26 10:00:00",
        )

        self.assertEqual(executions, [{"rounds": 1}])
        self.assertEqual(state.next_due_unix, 0.0)
        self.assertEqual(state.last_error, "boom")
        self.assertTrue(any("http_status=500 ok=False" in line for line in logs))

    def test_run_sequence_schedule_loop_persists_when_due_changes(self) -> None:
        stop = _StopAfterFirstWait()
        lock = threading.Lock()
        state = RunSequenceScheduleState(next_due_unix=100.0, enabled=True)
        state.template_body = {"rounds": 1}
        persisted = []

        run_run_sequence_schedule_loop(
            schedule_stop=stop,
            schedule_lock=lock,
            schedule_state=state,
            interval_sec=60,
            immediate_first=False,
            execute_run_sequence=lambda payload: ({"ok": True}, 200),
            resolve_next_due=lambda now, interval_sec: now + interval_sec,
            sleep=lambda seconds: None,
            now_unix=lambda: 100.0,
            log_info=lambda message: None,
            now_local_text=lambda: "2026-04-26 10:00:00",
            persist_state=lambda: persisted.append((state.enabled, state.next_due_unix, state.last_error)),
        )

        self.assertGreaterEqual(len(persisted), 2)
        self.assertIn((True, 160.0, ""), persisted)


if __name__ == '__main__':
    unittest.main()