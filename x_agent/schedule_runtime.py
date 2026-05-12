import time
from typing import Any, Callable, Dict, Optional


def run_analysis_schedule_loop(
    *,
    schedule_stop: Any,
    schedule_lock: Any,
    schedule_state: Any,
    poll_sec: int,
    maybe_trigger_analysis: Callable[[str], None],
    now_unix: Callable[[], float],
) -> None:
    while not schedule_stop.is_set():
        maybe_trigger_analysis("scheduler")
        with schedule_lock:
            schedule_state.next_due_unix = now_unix() + poll_sec
        if schedule_stop.wait(timeout=float(poll_sec)):
            return


def run_run_sequence_schedule_loop(
    *,
    schedule_stop: Any,
    schedule_lock: Any,
    schedule_state: Any,
    interval_sec: int,
    template_body: Dict[str, Any],
    immediate_first: bool,
    execute_run_sequence: Callable[[Dict[str, Any]], Any],
    resolve_next_due: Callable[[float, int], float],
    sleep: Callable[[float], None],
    now_unix: Callable[[], float],
    log_info: Callable[[str], None],
    now_local_text: Callable[[], str],
    persist_state: Optional[Callable[[], None]] = None,
) -> None:
    skip_first_wait = immediate_first
    is_first_cycle = True
    stop_after_cycle = False
    while not schedule_stop.is_set():
        if not skip_first_wait:
            while not schedule_stop.is_set():
                now = now_unix()
                with schedule_lock:
                    due = schedule_state.next_due_unix
                if due <= 0:
                    sleep(0.25)
                    continue
                if now >= due:
                    break
                wait_sec = min(1.0, max(0.05, due - now))
                if schedule_stop.wait(timeout=wait_sec):
                    return
            if schedule_stop.is_set():
                break
        else:
            skip_first_wait = False
        try:
            with schedule_lock:
                schedule_state.is_collecting = True
            if persist_state is not None:
                persist_state()
            payload, status = execute_run_sequence(dict(template_body))
            ts = now_local_text()
            ok = payload.get("ok")
            error_text = "" if ok else str(payload.get("error") or payload)
            with schedule_lock:
                schedule_state.last_error = error_text
            if persist_state is not None:
                persist_state()
            log_info(f"[run-sequence schedule {ts}] http_status={status} ok={ok}")
            if not ok:
                log_info(f"[run-sequence schedule] detail: {payload.get('error', payload)}")
                if immediate_first and is_first_cycle:
                    stop_after_cycle = True
        except Exception as exc:  # noqa: BLE001
            with schedule_lock:
                schedule_state.is_collecting = False
                schedule_state.last_error = str(exc)
            if persist_state is not None:
                persist_state()
            log_info(f"[run-sequence schedule] exception: {exc}")
            if immediate_first and is_first_cycle:
                stop_after_cycle = True
        finally:
            with schedule_lock:
                schedule_state.is_collecting = False
            is_first_cycle = False
            if stop_after_cycle:
                with schedule_lock:
                    schedule_state.enabled = False
                    schedule_state.next_due_unix = 0.0
                if persist_state is not None:
                    persist_state()
                return
            if not schedule_stop.is_set():
                with schedule_lock:
                    schedule_state.next_due_unix = resolve_next_due(now_unix(), interval_sec)
                if persist_state is not None:
                    persist_state()


def ensure_analysis_schedule_started(
    *,
    schedule_lock: Any,
    schedule_stop: Any,
    schedule_state: Any,
    poll_sec: int,
    thread_factory: Callable[..., Any],
    schedule_loop: Callable[[int], None],
) -> None:
    with schedule_lock:
        if schedule_state.thread is not None and schedule_state.thread.is_alive():
            return
        schedule_stop.clear()
        schedule_state.next_due_unix = time.time() + poll_sec
        schedule_state.thread = thread_factory(
            target=schedule_loop,
            args=(poll_sec,),
            daemon=True,
            name="x-agent-analysis-schedule",
        )
        schedule_state.thread.start()


def build_analysis_page_status(
    *,
    schedule_lock: Any,
    schedule_state: Any,
    analysis_run_lock: Any,
    backlog: Dict[str, Any],
    trigger_state: Dict[str, Any],
    latest_run: Optional[Any],
    analysis_max_chars: int,
    trigger_min_tweets: int,
    trigger_min_chars: int,
    format_datetime_local: Callable[[Optional[str]], str],
) -> Dict[str, Any]:
    with schedule_lock:
        thread_alive = schedule_state.thread is not None and schedule_state.thread.is_alive()
        interval_sec = schedule_state.interval_sec
        last_schedule_at = schedule_state.last_schedule_at_iso
        dispatch_inflight = schedule_state.dispatch_inflight

    out: Dict[str, Any] = {
        "intervalSec": interval_sec,
        "intervalMinutes": round(interval_sec / 60, 2),
        "strategyLabel": f"收集后立即检验 + {analysis_max_chars} 字预算",
        "strategySub": f"满 {trigger_min_tweets} 条或 {trigger_min_chars} 字触发，最长等待 {round(interval_sec / 60, 2)} 分钟",
        "pendingTweetCount": int(backlog.get("pendingTweetCount") or 0),
        "pendingAnalyzableTweetCount": int(backlog.get("pendingAnalyzableTweetCount") or 0),
        "pendingCharCount": int(backlog.get("pendingCharCount") or 0),
        "pendingSub": f"可分析 {int(backlog.get('pendingAnalyzableTweetCount') or 0)} 条 / 约 {int(backlog.get('pendingCharCount') or 0)} 字",
        "schedulerRunning": thread_alive,
        "analysisRunning": dispatch_inflight or analysis_run_lock.locked(),
        "lastScheduleAt": last_schedule_at or "",
        "lastScheduleAtLocal": format_datetime_local(last_schedule_at) if last_schedule_at else "—",
        "triggerMinTweets": trigger_min_tweets,
        "triggerMinChars": trigger_min_chars,
        "trigger": {
            "ready": bool(trigger_state.get("triggerReady")),
            "reason": str(trigger_state.get("triggerReason") or ""),
            "progressPercent": int(trigger_state.get("progressPercent") or 0),
            "progressHint": str(trigger_state.get("progressHint") or ""),
            "countRatio": float(trigger_state.get("countRatio") or 0.0),
            "charRatio": float(trigger_state.get("charRatio") or 0.0),
            "timeRatio": float(trigger_state.get("timeRatio") or 0.0),
            "waitedSec": int(trigger_state.get("waitedSec") or 0),
            "maxWaitSec": int(trigger_state.get("maxWaitSec") or 0),
        },
        "lastAnalysis": None,
    }
    if latest_run is not None:
        out["lastAnalysis"] = {
            "analysisRunId": int(latest_run["id"]),
            "ingestBatchId": int(latest_run["ingest_batch_id"] or 0),
            "tweetCount": int(latest_run["tweet_count"] or 0),
            "status": str(latest_run["status"] or ""),
            "createdAt": str(latest_run["created_at"] or ""),
            "createdAtLocal": format_datetime_local(latest_run["created_at"]),
        }
    return out


def start_run_sequence_schedule(
    *,
    schedule_lock: Any,
    schedule_stop: Any,
    schedule_state: Any,
    interval_sec: int,
    immediate_first: bool,
    template_body: Dict[str, Any],
    thread_factory: Callable[..., Any],
    schedule_loop: Callable[[int, Dict[str, Any], bool], None],
    resolve_start_due: Callable[[float, int, bool], float],
    utc_iso_from_timestamp: Callable[[float], str],
    explicit_next_due_unix: Optional[float] = None,
    persist_state: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    old_thread: Optional[Any] = None
    was_running = False

    with schedule_lock:
        if schedule_state.thread is not None and schedule_state.thread.is_alive():
            was_running = True
            old_thread = schedule_state.thread
            schedule_stop.set()

    if old_thread is not None and old_thread.is_alive():
        old_thread.join(timeout=5)

    with schedule_lock:
        next_due_unix = explicit_next_due_unix if explicit_next_due_unix is not None else resolve_start_due(time.time(), interval_sec, immediate_first)
        schedule_state.enabled = True
        schedule_state.interval_sec = interval_sec
        schedule_state.last_immediate = immediate_first
        schedule_state.template_body = dict(template_body)
        schedule_state.last_error = ""
        schedule_state.next_due_unix = next_due_unix
        schedule_stop.clear()
        schedule_state.thread = thread_factory(
            target=schedule_loop,
            args=(interval_sec, template_body, immediate_first),
            name="run-sequence-schedule",
            daemon=True,
        )
        schedule_state.thread.start()

    if persist_state is not None:
        persist_state()

    if immediate_first:
        msg = f"已{'更新' if was_running else '启动'}：立即执行第一轮，之后每 {interval_sec} 秒重复"
    else:
        msg = f"已{'更新' if was_running else '启动'}：首轮在 {interval_sec} 秒后执行，之后每 {interval_sec} 秒重复"

    return {
        "ok": True,
        "updated": was_running,
        "intervalSec": interval_sec,
        "immediateFirstRun": immediate_first,
        "message": msg,
        "templateBody": template_body,
        "nextScheduledRunAt": utc_iso_from_timestamp(schedule_state.next_due_unix),
    }


def stop_run_sequence_schedule(
    *,
    schedule_lock: Any,
    schedule_stop: Any,
    schedule_state: Any,
    persist_state: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    schedule_stop.set()
    thread = schedule_state.thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=5)
    with schedule_lock:
        schedule_state.enabled = False
        schedule_state.next_due_unix = 0.0
    if persist_state is not None:
        persist_state()
    return {"ok": True, "message": "已请求停止（守护线程将在本轮 wait 结束后退出）"}


def build_run_sequence_schedule_status(
    *,
    schedule_lock: Any,
    schedule_state: Any,
    default_interval_sec: int,
    get_agent_status: Callable[[], Dict[str, Any]],
    utc_iso_from_timestamp: Callable[[float], str],
) -> Dict[str, Any]:
    with schedule_lock:
        alive = schedule_state.thread is not None and schedule_state.thread.is_alive()
        due = schedule_state.next_due_unix
        last_at = schedule_state.last_run_at_iso
        last_error = schedule_state.last_error
        template_body = dict(schedule_state.template_body)
        interval_sec = schedule_state.interval_sec
        last_immediate = schedule_state.last_immediate
        is_collecting = schedule_state.is_collecting

    next_iso: Optional[str] = None
    if alive and due > 0:
        next_iso = utc_iso_from_timestamp(due)
    return {
        "running": alive,
        "isCollecting": is_collecting,
        "intervalSec": interval_sec,
        "defaultIntervalSec": default_interval_sec,
        "lastStartedImmediateFirstRun": last_immediate,
        "lastRunSequenceAt": last_at,
        "nextScheduledRunAt": next_iso,
        "templateBody": template_body,
        "lastError": last_error,
        "agent": get_agent_status(),
    }
