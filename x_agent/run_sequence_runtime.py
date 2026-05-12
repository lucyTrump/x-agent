import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional


SOURCE_TAB_SELECTORS = (
    'nav[aria-live="polite"]:first-child div[role="tablist"] div[role="presentation"]:nth-child(1)>div',
    'nav[aria-live="polite"]:first-child div[role="tablist"] div[role="presentation"]:nth-child(2)>div',
)


@dataclass
class RunSequenceConfig:
    upload_endpoint: str
    upload_endpoint_for_run: str
    collection_run_id: str
    rounds: int
    scroll_lines: int
    after_open: int
    close_timeout: int
    capture_timeout: int
    scroll_tick_px: int


def build_run_sequence_config(
    body: Optional[Dict[str, Any]],
    *,
    default_upload_endpoint: str,
    default_run_rounds: int,
    max_run_rounds: int,
    default_scroll_lines: int,
    max_scroll_lines: int,
    default_after_open_delay_sec: int,
    max_after_open_delay_sec: int,
    default_close_task_timeout_sec: int,
    default_capture_task_timeout_sec: int,
    max_task_timeout_sec: int,
    default_scroll_tick_px: int,
    bound_int: Callable[..., int],
    append_query_params: Callable[[str, Dict[str, str]], str],
    now_ms: Callable[[], int],
) -> RunSequenceConfig:
    body = body or {}
    upload_endpoint = body.get("uploadEndpoint") or default_upload_endpoint
    collection_run_id = f"runseq-{now_ms()}"
    upload_endpoint_for_run = append_query_params(upload_endpoint, {"collectionRunId": collection_run_id})
    rounds = bound_int(body.get("rounds"), default_run_rounds, min_v=1, max_v=max_run_rounds)
    scroll_lines = bound_int(
        body.get("scrollLines", body.get("scroll_lines")),
        default_scroll_lines,
        min_v=0,
        max_v=max_scroll_lines,
    )
    after_open = bound_int(
        body.get("afterOpenDelaySec", body.get("after_open_delay_sec")),
        default_after_open_delay_sec,
        min_v=0,
        max_v=max_after_open_delay_sec,
    )
    close_timeout = bound_int(
        body.get("closeTaskTimeoutSec", body.get("close_task_timeout_sec")),
        default_close_task_timeout_sec,
        min_v=1,
        max_v=max_task_timeout_sec,
    )
    capture_timeout = bound_int(
        body.get("captureTaskTimeoutSec", body.get("capture_task_timeout_sec")),
        default_capture_task_timeout_sec,
        min_v=1,
        max_v=max_task_timeout_sec,
    )
    scroll_tick_px = bound_int(
        body.get("scrollTickPx", body.get("scroll_tick_px")),
        default_scroll_tick_px,
        min_v=1,
        max_v=400,
    )
    return RunSequenceConfig(
        upload_endpoint=upload_endpoint,
        upload_endpoint_for_run=upload_endpoint_for_run,
        collection_run_id=collection_run_id,
        rounds=rounds,
        scroll_lines=scroll_lines,
        after_open=after_open,
        close_timeout=close_timeout,
        capture_timeout=capture_timeout,
        scroll_tick_px=scroll_tick_px,
    )


def execute_run_sequence(
    config: RunSequenceConfig,
    *,
    create_task: Callable[[str, Dict[str, Any]], Dict[str, Any]],
    wait_task_done: Callable[[int, int], Dict[str, Any]],
    open_new_chrome_home: Callable[[], None],
    sleep: Callable[[float], None],
    maybe_trigger_analysis: Callable[..., Dict[str, Any]],
    set_last_run_at_iso: Callable[[str], None],
    now_iso: Callable[[], str],
) -> tuple[Dict[str, Any], int]:
    results: list[Any] = []
    step_no = 0

    def add_result(entry: Dict[str, Any]) -> None:
        nonlocal step_no
        step_no += 1
        results.append({"step": step_no, **entry})

    def switch_source_tab(*, source_index: int, expect_list_change: bool) -> None:
        selector = SOURCE_TAB_SELECTORS[source_index]
        switch_task = create_task(
            "switch_source_tab",
            {
                "selector": selector,
                "sourceIndex": source_index + 1,
                "expectListChange": expect_list_change,
            },
        )
        switch_result = wait_task_done(int(switch_task["id"]), config.capture_timeout)
        add_result(
            {
                "phase": "switch-source",
                "source": source_index + 1,
                "selector": selector,
                "expectListChange": expect_list_change,
                "taskId": switch_task["id"],
                "result": switch_result,
            }
        )

    def run_single_capture(*, source_index: int, round_index: int) -> None:
        capture_task = create_task("capture", {"uploadEndpoint": config.upload_endpoint_for_run})
        capture_result = wait_task_done(int(capture_task["id"]), config.capture_timeout)
        add_result(
            {
                "phase": "capture",
                "source": source_index + 1,
                "round": round_index + 1,
                "taskId": capture_task["id"],
                "result": capture_result,
            }
        )

        scroll_task = create_task(
                "scroll",
                {"scrollLines": config.scroll_lines, "scrollTickPx": config.scroll_tick_px},
            )
        scroll_result = wait_task_done(int(scroll_task["id"]), config.capture_timeout)
        add_result(
                {
                    "phase": "scroll",
                    "source": source_index + 1,
                    "round": round_index + 1,
                    "taskId": scroll_task["id"],
                    "result": scroll_result,
                    "scrollMode": "plugin",
                    "scrollLines": config.scroll_lines,
                    "scrollTickPx": config.scroll_tick_px,
                }
            )

    try:
        close_task = create_task(
            "close_tabs",
            {"closeRule": {"mode": "strict_url", "domain": "x.com", "strictUrl": "https://x.com/home"}},
        )
        add_result(
            {
                "phase": "close-tabs",
                "taskId": close_task["id"],
                "result": wait_task_done(int(close_task["id"]), config.close_timeout),
            }
        )

        open_new_chrome_home()
        if config.after_open > 0:
            sleep(config.after_open)
        add_result({"phase": "open-home", "result": "opened"})

        switch_source_tab(source_index=0, expect_list_change=False)
        for index in range(config.rounds):
            run_single_capture(source_index=0, round_index=index)

        switch_source_tab(source_index=1, expect_list_change=True)
        for index in range(config.rounds):
            run_single_capture(source_index=1, round_index=index)

        payload = {
            "ok": True,
            "config": {
                "uploadEndpoint": config.upload_endpoint,
                "rounds": config.rounds,
                "sourceRounds": 2 * config.rounds,
                "sourceSelectors": list(SOURCE_TAB_SELECTORS),
                "scrollLines": config.scroll_lines,
                "scrollMode": "plugin",
                "scrollTickPx": config.scroll_tick_px,
                "afterOpenDelaySec": config.after_open,
                "closeTaskTimeoutSec": config.close_timeout,
                "captureTaskTimeoutSec": config.capture_timeout,
                "collectionRunId": config.collection_run_id,
            },
            "results": results,
        }
        payload["analysisTrigger"] = maybe_trigger_analysis(
            "run-sequence-complete",
            config.collection_run_id,
            enforce_char_limit=False,
            allow_during_collection=False,
        )
        set_last_run_at_iso(now_iso())
        return payload, 200
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "results": results}, 500
