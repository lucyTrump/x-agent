import json
from typing import Any, Callable, Dict, Optional


def build_server_hello_payload(*, heartbeat_interval_sec: int, server_time: str) -> Dict[str, Any]:
    return {
        "type": "server_hello",
        "heartbeatIntervalSec": heartbeat_interval_sec,
        "serverTime": server_time,
    }


def parse_ws_payload(raw: Any) -> Optional[Dict[str, Any]]:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="ignore")
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def handle_agent_ws_payload(
    payload: Dict[str, Any],
    *,
    now_iso: Callable[[], str],
    set_agent_seen: Callable[[], None],
    set_client_info: Callable[[str, str], None],
    send_json: Callable[[Dict[str, Any]], None],
    flush_pending_task_to_agent: Callable[[], None],
    normalize_task_id: Callable[[Any], Optional[int]],
    save_task_result: Callable[[int, Dict[str, Any]], None],
) -> None:
    set_agent_seen()
    msg_type = str(payload.get("type") or "").strip()
    if msg_type == "hello":
        set_client_info(
            str(payload.get("client") or "chrome-a11y-exporter"),
            str(payload.get("version") or ""),
        )
        send_json({"type": "hello_ack", "serverTime": now_iso()})
        flush_pending_task_to_agent()
        return

    if msg_type == "heartbeat":
        send_json({"type": "heartbeat_ack", "serverTime": now_iso()})
        return

    if msg_type != "task_result":
        return

    task_id = normalize_task_id(payload.get("taskId"))
    if task_id is None:
        return
    save_task_result(
        task_id,
        {
            "ok": bool(payload.get("ok", False)),
            "type": payload.get("taskType") or payload.get("type") or "",
            "detail": payload.get("detail", ""),
            "receivedAt": now_iso(),
        },
    )


def serve_agent_ws(
    ws: Any,
    *,
    connection_id: str,
    hello_payload: Dict[str, Any],
    send_json: Callable[[Dict[str, Any]], None],
    set_agent_connection: Callable[[Any, str], None],
    clear_agent_connection: Callable[[str, str], None],
    handle_payload: Callable[[Dict[str, Any]], None],
) -> None:
    set_agent_connection(ws, connection_id)
    try:
        send_json(hello_payload)
        while True:
            raw = ws.receive()
            if raw is None:
                break
            payload = parse_ws_payload(raw)
            if payload is None:
                continue
            handle_payload(payload)
    except Exception as exc:  # noqa: BLE001
        clear_agent_connection(connection_id, f"WebSocket 连接异常: {exc}")
        return
    clear_agent_connection(connection_id, "")