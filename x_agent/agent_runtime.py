import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional


@dataclass
class AgentRuntimeState:
    pending_task: Optional[Dict[str, Any]] = None
    task_results: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    ws_conn: Any = None
    ws_connection_id: Optional[str] = None
    ws_connected_at_iso: str = ""
    ws_last_seen_at_iso: str = ""
    ws_last_seen_unix: float = 0.0
    ws_last_error: str = ""
    ws_client: str = ""
    ws_version: str = ""


def create_task(
    state: AgentRuntimeState,
    *,
    task_lock: Any,
    task_type: str,
    payload: Dict[str, Any],
    now_ms: Callable[[], int],
    dispatch_task_to_agent: Callable[[Dict[str, Any]], bool],
) -> Dict[str, Any]:
    task = {"id": now_ms(), "type": task_type, **payload}
    dispatched = dispatch_task_to_agent(task)
    with task_lock:
        state.pending_task = None if dispatched else task
    return task


def pop_pending_task(state: AgentRuntimeState, *, task_lock: Any) -> Optional[Dict[str, Any]]:
    with task_lock:
        task = state.pending_task
        state.pending_task = None
    return task


def save_task_result(state: AgentRuntimeState, *, task_lock: Any, task_id: int, result: Dict[str, Any]) -> None:
    with task_lock:
        state.task_results[task_id] = result


def pop_task_result(state: AgentRuntimeState, *, task_lock: Any, task_id: int) -> Optional[Dict[str, Any]]:
    with task_lock:
        return state.task_results.pop(task_id, None)


def set_agent_seen(state: AgentRuntimeState, *, now_unix: float, now_iso: str) -> None:
    state.ws_last_seen_unix = now_unix
    state.ws_last_seen_at_iso = now_iso


def set_agent_connection(
    state: AgentRuntimeState,
    *,
    agent_ws_lock: Any,
    ws: Any,
    connection_id: str,
    now_iso: str,
    now_unix: float,
) -> None:
    with agent_ws_lock:
        state.ws_conn = ws
        state.ws_connection_id = connection_id
        state.ws_connected_at_iso = now_iso
        state.ws_last_error = ""
        state.ws_last_seen_unix = now_unix
        state.ws_last_seen_at_iso = now_iso


def clear_agent_connection(
    state: AgentRuntimeState,
    *,
    agent_ws_lock: Any,
    connection_id: Optional[str],
    error_message: str = "",
) -> None:
    with agent_ws_lock:
        if connection_id is not None and state.ws_connection_id != connection_id:
            return
        state.ws_conn = None
        state.ws_connection_id = None
        state.ws_connected_at_iso = ""
        if error_message:
            state.ws_last_error = error_message
        state.ws_client = ""
        state.ws_version = ""


def get_agent_ws_status(
    state: AgentRuntimeState,
    *,
    agent_ws_lock: Any,
    stale_after_sec: int,
    heartbeat_interval_sec: int,
    now_unix: float,
    format_datetime_local: Callable[[Optional[str]], str],
) -> Dict[str, Any]:
    with agent_ws_lock:
        connected = (
            state.ws_conn is not None
            and state.ws_last_seen_unix > 0
            and (now_unix - state.ws_last_seen_unix) <= stale_after_sec
        )
        return {
            "connected": connected,
            "transport": "websocket",
            "client": state.ws_client,
            "version": state.ws_version,
            "connectedAt": state.ws_connected_at_iso,
            "connectedAtLocal": format_datetime_local(state.ws_connected_at_iso) if state.ws_connected_at_iso else "—",
            "lastSeenAt": state.ws_last_seen_at_iso,
            "lastSeenAtLocal": format_datetime_local(state.ws_last_seen_at_iso) if state.ws_last_seen_at_iso else "—",
            "lastError": state.ws_last_error,
            "heartbeatIntervalSec": heartbeat_interval_sec,
            "staleAfterSec": stale_after_sec,
        }


def dispatch_task_to_agent(
    state: AgentRuntimeState,
    *,
    agent_ws_lock: Any,
    agent_ws_send_lock: Any,
    task: Dict[str, Any],
    clear_agent_connection: Callable[[Optional[str], str], None],
) -> bool:
    with agent_ws_lock:
        ws = state.ws_conn
        connection_id = state.ws_connection_id
    if ws is None or connection_id is None:
        return False
    try:
        with agent_ws_send_lock:
            ws.send(json.dumps({"type": "task", "task": task}, ensure_ascii=False))
        return True
    except Exception as exc:  # noqa: BLE001
        clear_agent_connection(connection_id, f"WebSocket 发送失败: {exc}")
        return False


def flush_pending_task_to_agent(
    state: AgentRuntimeState,
    *,
    task_lock: Any,
    dispatch_task_to_agent: Callable[[Dict[str, Any]], bool],
) -> None:
    with task_lock:
        queued_task = state.pending_task
    if not queued_task:
        return
    if dispatch_task_to_agent(queued_task):
        with task_lock:
            if state.pending_task and state.pending_task.get("id") == queued_task.get("id"):
                state.pending_task = None


def wait_task_done(
    state: AgentRuntimeState,
    *,
    task_lock: Any,
    task_id: int,
    timeout_seconds: int,
    task_type: str,
    sleep: Callable[[float], None],
    now_unix: Callable[[], float],
) -> Dict[str, Any]:
    start = now_unix()
    while now_unix() - start < timeout_seconds:
        result = pop_task_result(state, task_lock=task_lock, task_id=task_id)
        if result is not None:
            return result
        sleep(0.3)
    raise TimeoutError(f"任务超时: {task_type}#{task_id}（等待 {timeout_seconds} 秒）")
