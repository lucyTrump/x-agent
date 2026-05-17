import io
import json
import unittest
from urllib import error as urllib_error

from x_agent.analysis_clients import (
    LOCALIZE_RAW_DELIMITER,
    call_analysis_model,
    call_analysis_two_stage_with_fallback,
    normalize_analysis_report,
    ping_openai_compatible_chat,
    push_analysis_to_telegram,
    resolve_telegram_chat_id,
    strip_json_fence,
)


class _FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self) -> bytes:
        return json.dumps(self._payload, ensure_ascii=False).encode("utf-8")


class AnalysisClientsTest(unittest.TestCase):
    def test_call_analysis_model_parses_fenced_json_from_content_list(self) -> None:
        def fake_urlopen(req, timeout=0):
            self.assertEqual(timeout, 12)
            return _FakeResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "content": [
                                    {"type": "text", "text": "```json\n{\"executive_summary\": \"ok\"}\n```"}
                                ]
                            }
                        }
                    ]
                }
            )

        report, raw_text = call_analysis_model(
            prompt_text="hello",
            openai_baseurl="https://example.com",
            openai_key="key",
            openai_model="gpt-test",
            analysis_timeout_sec=12,
            system_prompt="system",
            normalize_report=normalize_analysis_report,
            urlopen=fake_urlopen,
        )

        self.assertEqual(report["executive_summary"], "ok")
        self.assertEqual(report["key_narratives"], [])
        self.assertIn("executive_summary", raw_text)

    def test_ping_openai_compatible_chat_returns_trimmed_content(self) -> None:
        def fake_urlopen(req, timeout=0):
            self.assertIn("/v1/chat/completions", req.full_url)
            return _FakeResponse(
                {
                    "choices": [
                        {"message": {"content": "pong"}},
                    ]
                }
            )

        text = ping_openai_compatible_chat(
            openai_baseurl="https://example.com",
            openai_key="key",
            openai_model="m1",
            timeout_sec=12,
            urlopen=fake_urlopen,
        )
        self.assertEqual(text, "pong")

    def test_ping_openai_compatible_chat_wraps_http_error(self) -> None:
        def fake_urlopen(req, timeout=0):
            raise urllib_error.HTTPError(
                url="https://example.com",
                code=401,
                msg="nope",
                hdrs=None,
                fp=io.BytesIO(b'{"error":"bad", "api_key":"secret-key"}'),
            )

        with self.assertRaisesRegex(RuntimeError, "模型调用失败 HTTP 401") as cm:
            ping_openai_compatible_chat(
                openai_baseurl="https://example.com",
                openai_key="key",
                openai_model="m1",
                timeout_sec=12,
                urlopen=fake_urlopen,
            )
        self.assertNotIn("secret-key", str(cm.exception))
        self.assertIn("***", str(cm.exception))

    def test_ping_openai_compatible_chat_wraps_non_json_response(self) -> None:
        class RawResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self) -> bytes:
                return b"not json"

        with self.assertRaisesRegex(RuntimeError, "模型响应不是合法 JSON"):
            ping_openai_compatible_chat(
                openai_baseurl="https://example.com",
                openai_key="key",
                openai_model="m1",
                timeout_sec=12,
                urlopen=lambda req, timeout=0: RawResponse(),
            )

    def test_call_analysis_two_stage_runs_localize_after_analysis(self) -> None:
        calls = []

        def fake_urlopen(req, timeout=0):
            body = json.loads(req.data.decode("utf-8"))
            calls.append(body["messages"][-1]["content"])
            if len(calls) == 1:
                payload = {"executive_summary": "weak signal in English"}
            else:
                payload = {"executive_summary": "英文弱信号"}
            return _FakeResponse(
                {
                    "choices": [
                        {"message": {"content": json.dumps(payload, ensure_ascii=False)}}
                    ]
                }
            )

        report, raw = call_analysis_two_stage_with_fallback(
            prompt_text="analyze",
            providers=[{"baseurl": "https://example.com", "key": "k", "model": "m"}],
            analysis_timeout_sec=12,
            system_prompt="stage1-system",
            localize_system_prompt="stage2-system",
            urlopen=fake_urlopen,
        )

        self.assertEqual(len(calls), 2)
        self.assertIn("weak signal in English", calls[1])
        self.assertEqual(report["executive_summary"], "英文弱信号")
        self.assertIn(LOCALIZE_RAW_DELIMITER, raw)

    def test_call_analysis_model_wraps_http_error(self) -> None:
        def fake_urlopen(req, timeout=0):
            raise urllib_error.HTTPError(
                url="https://example.com",
                code=500,
                msg="boom",
                hdrs=None,
                fp=io.BytesIO(b'{"error":"bad"}'),
            )

        with self.assertRaisesRegex(RuntimeError, "模型调用失败 HTTP 500"):
            call_analysis_model(
                prompt_text="hello",
                openai_baseurl="https://example.com",
                openai_key="key",
                openai_model="gpt-test",
                analysis_timeout_sec=12,
                system_prompt="system",
                urlopen=fake_urlopen,
            )

    def test_strip_json_fence_removes_markdown_wrapper(self) -> None:
        self.assertEqual(strip_json_fence("```json\n{\"a\":1}\n```"), '{"a":1}')

    def test_resolve_telegram_chat_id_prefers_configured_value(self) -> None:
        self.assertEqual(
            resolve_telegram_chat_id(
                configured_chat_id="123",
                telegram_api_request=lambda method, payload: {},
            ),
            "123",
        )

    def test_push_analysis_to_telegram_sends_split_messages(self) -> None:
        calls = []

        def fake_telegram_api_request(method, payload):
            calls.append((method, payload))
            if method == "getUpdates":
                return {"ok": True, "result": [{"message": {"chat": {"id": 42}}}]}
            return {"ok": True}

        result = push_analysis_to_telegram(
            bot_token="token",
            configured_chat_id="",
            report={"executive_summary": "ok"},
            metadata={"title": "home"},
            ingest_batch_id=1,
            analysis_run_id=2,
            tweet_count=3,
            format_analysis_for_telegram=lambda **kwargs: "part-1\npart-2",
            split_telegram_message=lambda text, limit: ["part-1", "part-2"],
            telegram_api_request=fake_telegram_api_request,
        )

        self.assertEqual(result["telegramStatus"], "sent")
        self.assertEqual(calls[0][0], "getUpdates")
        self.assertEqual(calls[1][0], "sendMessage")
        self.assertEqual(calls[2][0], "sendMessage")
        self.assertEqual(calls[1][1]["chat_id"], "42")

    def test_push_analysis_to_telegram_skips_without_token(self) -> None:
        result = push_analysis_to_telegram(
            bot_token="",
            configured_chat_id="",
            report={},
            metadata={},
            ingest_batch_id=1,
            analysis_run_id=2,
            tweet_count=3,
            format_analysis_for_telegram=lambda **kwargs: "ignored",
            split_telegram_message=lambda text, limit: [text],
            telegram_api_request=lambda method, payload: {"ok": True},
        )

        self.assertEqual(result["telegramStatus"], "skipped")


if __name__ == "__main__":
    unittest.main()