import json
import unittest

from x_agent.agent_transport import build_server_hello_payload, handle_agent_ws_payload, parse_ws_payload, serve_agent_ws


class _FakeWs:
    def __init__(self, incoming=None) -> None:
        self.incoming = list(incoming or [])
        self.sent = []

    def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    def receive(self):
        if not self.incoming:
            return None
        return self.incoming.pop(0)


class AgentTransportTest(unittest.TestCase):
    def test_parse_ws_payload_handles_bytes_and_invalid_json(self) -> None:
        self.assertEqual(parse_ws_payload(b'{"type":"heartbeat"}')["type"], "heartbeat")
        self.assertIsNone(parse_ws_payload("not-json"))
        self.assertIsNone(parse_ws_payload([1, 2, 3]))

    def test_handle_hello_updates_client_and_flushes_queue(self) -> None:
        sent = []
        client_info = []
        flush_calls = []

        handle_agent_ws_payload(
            {"type": "hello", "client": "extension", "version": "1.2.3"},
            now_iso=lambda: "2026-04-26T10:00:00Z",
            set_agent_seen=lambda: None,
            set_client_info=lambda client, version: client_info.append((client, version)),
            send_json=lambda payload: sent.append(payload),
            flush_pending_task_to_agent=lambda: flush_calls.append(True),
            normalize_task_id=lambda raw: None,
            save_task_result=lambda task_id, result: None,
        )

        self.assertEqual(client_info, [("extension", "1.2.3")])
        self.assertEqual(sent, [{"type": "hello_ack", "serverTime": "2026-04-26T10:00:00Z"}])
        self.assertEqual(flush_calls, [True])

    def test_handle_task_result_persists_normalized_result(self) -> None:
        saved = []

        handle_agent_ws_payload(
            {"type": "task_result", "taskId": "7", "taskType": "capture", "ok": True, "detail": "done"},
            now_iso=lambda: "2026-04-26T10:00:00Z",
            set_agent_seen=lambda: None,
            set_client_info=lambda client, version: None,
            send_json=lambda payload: None,
            flush_pending_task_to_agent=lambda: None,
            normalize_task_id=lambda raw: int(raw),
            save_task_result=lambda task_id, result: saved.append((task_id, result)),
        )

        self.assertEqual(
            saved,
            [
                (
                    7,
                    {
                        "ok": True,
                        "type": "capture",
                        "detail": "done",
                        "receivedAt": "2026-04-26T10:00:00Z",
                    },
                )
            ],
        )

    def test_serve_agent_ws_sends_hello_and_processes_messages(self) -> None:
        ws = _FakeWs([json.dumps({"type": "heartbeat"})])
        cleared = []
        handled = []

        serve_agent_ws(
            ws,
            connection_id="conn-1",
            hello_payload=build_server_hello_payload(
                heartbeat_interval_sec=15,
                server_time="2026-04-26T10:00:00Z",
            ),
            send_json=lambda payload: ws.send(json.dumps(payload, ensure_ascii=False)),
            set_agent_connection=lambda current_ws, connection_id: handled.append(("connected", connection_id)),
            clear_agent_connection=lambda connection_id, message: cleared.append((connection_id, message)),
            handle_payload=lambda payload: handled.append(("payload", payload["type"])),
        )

        self.assertEqual(ws.sent[0]["type"], "server_hello")
        self.assertEqual(handled, [("connected", "conn-1"), ("payload", "heartbeat")])
        self.assertEqual(cleared, [("conn-1", "")])


if __name__ == '__main__':
    unittest.main()