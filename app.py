import html
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup, Tag
from flask import Flask, jsonify, request, Response, send_from_directory
from flask_sock import Sock
from x_agent.analysis_clients import (
    build_analysis_system_prompt,
    build_analysis_user_prompt,
    build_default_localize_system_prompt,
    call_analysis_two_stage_with_fallback as call_analysis_two_stage_with_fallback_client,
    call_chat_completion_with_fallback as call_chat_completion_with_fallback_client,
    call_json_chat_completion_with_fallback as call_json_chat_completion_with_fallback_client,
    normalize_analysis_report,
    ping_openai_compatible_chat as ping_openai_compatible_chat_client,
    push_analysis_to_telegram as push_analysis_to_telegram_client,
    telegram_api_request as telegram_api_request_client,
)
from x_agent.analysis_prompt_template import (
    ANALYSIS_PROMPT_PACK_SETTINGS_KEY,
    SAMPLE_INPUT_PAYLOAD,
    factory_prompt_pack,
    merge_preview_profile,
    normalize_prompt_pack,
    render_user_prompt,
    resolve_profile_for_metadata,
    schema_hints,
    validate_prompt_pack,
    build_standalone_humanizer_system_prompt,
)
from x_agent.humanizer import (
    build_humanize_user_message,
    normalize_humanize_output,
    validate_humanize_text,
)
from x_agent.analysis_orchestrator import dispatch_pending_analysis as dispatch_pending_analysis_flow, get_pending_analysis_backlog as get_pending_analysis_backlog_flow, load_pending_tweets_for_analysis as load_pending_tweets_for_analysis_flow, maybe_trigger_analysis as maybe_trigger_analysis_flow, run_pending_analysis_once as run_pending_analysis_once_flow
from x_agent.analysis_runtime import analyze_ingest_batch as analyze_ingest_batch_flow
from x_agent.analysis_payload import build_analysis_input
from x_agent.analysis_service import format_analysis_for_telegram, get_analysis_trigger_state, split_telegram_message
from x_agent.airdrop_x_publish import (
    build_airdrop_draft_system_prompt,
    AIRDROP_RANK_SYSTEM,
    apply_airdrop_draft_response,
    apply_airdrop_rank_response,
    build_airdrop_draft_user_message,
    build_airdrop_rank_user_message,
    sanitize_airdrop_watchlist,
)
from x_agent.common import append_query_params, iso_to_unix, normalize_collection_run_id, utc_iso_z_from_timestamp
from x_agent.openai_catalog import (
    catalog_entry_public,
    fetch_openai_compatible_model_ids,
    normalize_catalog_entry_for_storage,
    normalize_catalog_key,
    normalize_llm_baseurl,
)
from x_agent.desktop_runtime import open_new_chrome_home as open_new_chrome_home_runtime
from x_agent.repositories.airdrop_publish_repository import (
    ensure_airdrop_publish_db_schema as ensure_airdrop_publish_db_schema_repo,
    list_airdrop_posted_to_x_at as list_airdrop_posted_to_x_at_repo,
    load_airdrop_publish_state as load_airdrop_publish_state_repo,
    upsert_airdrop_publish_state as upsert_airdrop_publish_state_repo,
)
from x_agent.repositories.analysis_repository import (
    ensure_analysis_db_schema as ensure_analysis_db_schema_repo,
    load_analysis_run_by_id as load_analysis_run_by_id_repo,
    load_analysis_run_count,
    load_latest_analysis_run_summary,
    load_latest_success_analysis_run,
    load_latest_success_input_json,
    load_recent_analysis_runs,
    save_analysis_run,
    update_analysis_run_telegram_result as update_analysis_run_telegram_result_repo,
)
from x_agent.repositories.ingest_repository import ensure_ingest_db_schema as ensure_ingest_db_schema_repo, ingest_tweet_rows
from x_agent.repositories.settings_repository import ensure_settings_db_schema, load_settings, save_settings
from x_agent.repositories.tweet_repository import load_data_browser_page, load_ingest_batch_for_analysis, load_latest_ingest_batch_for_analysis, load_next_unanalyzed_batch_for_analysis, mark_tweets_analyzed
from x_agent.run_sequence_schedule import AnalysisScheduleState, RunSequenceScheduleState
from x_agent.pages import (
    ANALYSIS_LLM_SETUP_BANNER_HTML,
    extract_tweet_content,
    render_analysis_html,
    render_data_browser_html,
    render_data_browser_pager_html,
    render_data_browser_tweet_rows_html,
    render_data_missing_html,
    render_notable_items,
    render_object_list,
    render_schedule_ui_html,
    render_settings_html,
    render_string_list,
)
from x_agent.agent_runtime import AgentRuntimeState, clear_agent_connection as clear_agent_connection_state, create_task as create_task_state, dispatch_task_to_agent as dispatch_task_to_agent_state, flush_pending_task_to_agent as flush_pending_task_to_agent_state, get_agent_ws_status as get_agent_ws_status_state, pop_pending_task as pop_pending_task_state, save_task_result as save_task_result_state, set_agent_connection as set_agent_connection_state, set_agent_seen as set_agent_seen_state, wait_task_done as wait_task_done_state
from x_agent.agent_transport import build_server_hello_payload, handle_agent_ws_payload, serve_agent_ws
from x_agent.app_config import load_app_config
from x_agent.run_sequence_runtime import build_run_sequence_config, execute_run_sequence
from x_agent.schedule_runtime import build_analysis_page_status, build_run_sequence_schedule_status, ensure_analysis_schedule_started, run_analysis_schedule_loop, run_run_sequence_schedule_loop, start_run_sequence_schedule, stop_run_sequence_schedule
from x_agent.scheduler import resolve_schedule_next_due, resolve_schedule_start_due
from werkzeug.exceptions import HTTPException as WerkzeugHTTPException

app = Flask(__name__)
sock = Sock(app)

# HTTP 错误时写入终端的最大正文长度（字符）；避免极端大包刷爆终端。
_HTTP_ERROR_LOG_MAX_CHARS = 512_000


_HTTP_ERROR_LOG_SENSITIVE_KEYS = {
    "authorization",
    "apikey",
    "api_key",
    "key",
    "openai_key",
    "password",
    "secret",
    "telegram_bot_token",
    "token",
}


def _mask_sensitive_log_value(value: Any) -> Any:
    if isinstance(value, dict):
        masked: Dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            if key.lower() in _HTTP_ERROR_LOG_SENSITIVE_KEYS or any(part in key.lower() for part in ("token", "secret", "password")):
                masked[key] = SENSITIVE_MASK
            else:
                masked[key] = _mask_sensitive_log_value(v)
        return masked
    if isinstance(value, list):
        return [_mask_sensitive_log_value(v) for v in value]
    return value


def _mask_sensitive_log_text(raw: str) -> str:
    text = raw or ""
    try:
        parsed = json.loads(text)
    except Exception:  # noqa: BLE001
        parsed = None
    if isinstance(parsed, (dict, list)):
        text = json.dumps(_mask_sensitive_log_value(parsed), ensure_ascii=False)
    text = re.sub(r"(?i)(Authorization\s*:\s*Bearer\s+)[^\s\",}]+", rf"\1{SENSITIVE_MASK}", text)
    text = re.sub(
        r'(?i)(["\']?(?:api_?key|openai_key|key|token|secret|password|telegram_bot_token)["\']?\s*[:=]\s*["\']?)[^"\'\s,}]+',
        rf"\1{SENSITIVE_MASK}",
        text,
    )
    return text


def _truncate_http_error_log_text(raw: str) -> str:
    if len(raw) > _HTTP_ERROR_LOG_MAX_CHARS:
        return raw[:_HTTP_ERROR_LOG_MAX_CHARS] + f"\n... [truncated, total {len(raw)} chars]"
    return raw or "(empty)"


def _http_error_log_request_body() -> str:
    try:
        raw = request.get_data(as_text=True)
    except Exception as exc:  # noqa: BLE001
        return f"<request body unreadable: {exc}>"
    return _truncate_http_error_log_text(_mask_sensitive_log_text(raw))


def _http_error_log_response_body(response: Response) -> str:
    try:
        raw = response.get_data(as_text=True)
    except Exception as exc:  # noqa: BLE001
        return f"<response body unreadable: {exc}>"
    return _truncate_http_error_log_text(_mask_sensitive_log_text(raw))


_UNSAFE_LOCAL_API_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_ALLOWED_LOCAL_ORIGIN_HOSTS = {"127.0.0.1", "localhost"}


def _is_allowed_local_origin_header(value: str) -> bool:
    origin = str(value or "").strip()
    if not origin:
        return True
    if origin.startswith("chrome-extension://"):
        return True
    try:
        from urllib.parse import urlparse

        parsed = urlparse(origin)
    except Exception:  # noqa: BLE001
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    return str(parsed.hostname or "").lower() in _ALLOWED_LOCAL_ORIGIN_HOSTS


@app.before_request
def _reject_cross_site_unsafe_local_api_requests():
    if request.method not in _UNSAFE_LOCAL_API_METHODS:
        return None
    origin = request.headers.get("Origin", "")
    referer = request.headers.get("Referer", "")
    if origin and not _is_allowed_local_origin_header(origin):
        return jsonify({"ok": False, "error": "拒绝非本机页面发起的本地 API 请求"}), 403
    if not origin and referer and not _is_allowed_local_origin_header(referer):
        return jsonify({"ok": False, "error": "拒绝非本机页面发起的本地 API 请求"}), 403
    return None


@app.after_request
def _log_http_error_responses_to_terminal(response: Response) -> Response:
    """4xx/5xx 时把完整请求与响应正文打到 stderr，便于 ./dev.sh 终端排查。"""
    if response.status_code < 400:
        return response
    try:
        lines = [
            "=" * 72,
            f"[HTTP {response.status_code}] {request.method} {request.full_path or request.path}",
            f"endpoint={getattr(request, 'endpoint', None)!s} remote={request.remote_addr!s}",
            "--- request body ---",
            _http_error_log_request_body(),
            "--- response body ---",
            _http_error_log_response_body(response),
            "=" * 72,
        ]
        print("\n".join(lines), flush=True, file=sys.stderr)
    except Exception as log_exc:  # noqa: BLE001
        print(f"[x-agent] HTTP error logging failed: {log_exc}", flush=True, file=sys.stderr)
    return response


@app.teardown_request
def _log_unhandled_request_exceptions(exc: Optional[BaseException]) -> None:
    """视图未捕获的异常：完整 traceback 打到 stderr（HTTP 层已映射的 Werkzeug 异常跳过）。"""
    if exc is None:
        return
    if isinstance(exc, (SystemExit, KeyboardInterrupt)):
        return
    if isinstance(exc, WerkzeugHTTPException):
        return
    try:
        print("=" * 72, flush=True, file=sys.stderr)
        print(f"[UNHANDLED EXCEPTION] {request.method} {request.full_path or request.path}", flush=True, file=sys.stderr)
        traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr, chain=True)
        print("--- request body (at exception) ---", flush=True, file=sys.stderr)
        print(_http_error_log_request_body(), flush=True, file=sys.stderr)
        print("=" * 72, flush=True, file=sys.stderr)
    except Exception as log_exc:  # noqa: BLE001
        print(f"[x-agent] teardown logging failed: {log_exc}", flush=True, file=sys.stderr)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
APP_CONFIG = load_app_config(BASE_DIR)
DB_PATH = APP_CONFIG.default_db_path
ANALYSIS_DB_PATH = APP_CONFIG.default_analysis_db_path
SETTINGS_DB_PATH = DATA_DIR / "x-agent-settings.db"
AIRDROP_PUBLISH_DB_PATH = DATA_DIR / "x-agent-airdrop-publish.db"

_db_init_lock = threading.Lock()
_db_initialized = False
_analysis_db_init_lock = threading.Lock()
_analysis_db_initialized = False

MAX_CHUNKS = APP_CONFIG.max_chunks
MAX_UPLOAD_HTML_UTF16 = APP_CONFIG.max_upload_html_utf16
TARGET_HOME_URL = APP_CONFIG.target_home_url

DEFAULT_UPLOAD_ENDPOINT = APP_CONFIG.default_upload_endpoint
DEFAULT_RUN_ROUNDS = APP_CONFIG.default_run_rounds
MAX_RUN_ROUNDS = APP_CONFIG.max_run_rounds
DEFAULT_SCROLL_LINES = APP_CONFIG.default_scroll_lines
MAX_SCROLL_LINES = APP_CONFIG.max_scroll_lines
DEFAULT_SCROLL_TICK_PX = APP_CONFIG.default_scroll_tick_px
DEFAULT_AFTER_OPEN_DELAY_SEC = APP_CONFIG.default_after_open_delay_sec
MAX_AFTER_OPEN_DELAY_SEC = APP_CONFIG.max_after_open_delay_sec
DEFAULT_CLOSE_TASK_TIMEOUT_SEC = APP_CONFIG.default_close_task_timeout_sec
DEFAULT_CAPTURE_TASK_TIMEOUT_SEC = APP_CONFIG.default_capture_task_timeout_sec
MAX_TASK_TIMEOUT_SEC = APP_CONFIG.max_task_timeout_sec
SCHEDULE_INTERVAL_SEC_DEFAULT = APP_CONFIG.schedule_interval_sec_default
HTTP_LISTEN_PORT = 8787

OPENAI_BASEURL = APP_CONFIG.openai_baseurl
OPENAI_KEY = APP_CONFIG.openai_key
OPENAI_MODEL = APP_CONFIG.openai_model
ANALYSIS_TIMEOUT_SEC = APP_CONFIG.analysis_timeout_sec
ANALYSIS_MAX_TWEETS_HARD = APP_CONFIG.analysis_max_tweets_hard
ANALYSIS_MAX_CHARS = APP_CONFIG.analysis_max_chars
ANALYSIS_TRIGGER_MIN_TWEETS = APP_CONFIG.analysis_trigger_min_tweets
ANALYSIS_TRIGGER_MIN_CHARS = APP_CONFIG.analysis_trigger_min_chars
ANALYSIS_POLL_SEC = APP_CONFIG.analysis_poll_sec


TELEGRAM_BOT_TOKEN = APP_CONFIG.telegram_bot_token
TELEGRAM_CHAT_ID = APP_CONFIG.telegram_chat_id.strip()

AGENT_WS_HEARTBEAT_INTERVAL_SEC = APP_CONFIG.agent_ws_heartbeat_interval_sec
AGENT_WS_STALE_AFTER_SEC = APP_CONFIG.agent_ws_stale_after_sec

task_lock = threading.Lock()
_agent_ws_lock = threading.Lock()
_agent_ws_send_lock = threading.Lock()
_run_sequence_lock = threading.Lock()
_schedule_lock = threading.Lock()
_analysis_schedule_lock = threading.Lock()
_analysis_run_lock = threading.Lock()

_schedule_stop = threading.Event()
_analysis_schedule_stop = threading.Event()
_runtime_settings_lock = threading.Lock()
_integration_settings_lock = threading.Lock()
_analysis_prompt_lock = threading.Lock()

_run_sequence_schedule_state = RunSequenceScheduleState(interval_sec=900)
_analysis_schedule_state = AnalysisScheduleState(interval_sec=ANALYSIS_POLL_SEC)
_agent_runtime_state = AgentRuntimeState()

# POST /run-sequence 与 /run-sequence/now 合并请求体时使用；不参与 run-sequence 配置。
_RUN_SEQUENCE_SCHEDULE_ONLY_KEYS = frozenset(
    {"intervalSec", "interval_sec", "immediateFirstRun", "immediate_first_run"},
)

RUN_SEQUENCE_SCHEDULE_SETTINGS_KEY = "run_sequence_schedule"
OPENAI_PROVIDER_CATALOG_SETTINGS_KEY = "openai_provider_catalog"
RUN_SEQUENCE_SCHEDULE_RESTORE_GRACE_SEC = 8.0
SENSITIVE_MASK = "***"

_openai_provider_catalog: List[Dict[str, Any]] = []

SETTINGS_PAGE_HIDDEN_RUNTIME_KEYS = {
    "analysis_max_chars",
    "analysis_poll_sec",
    "analysis_trigger_min_tweets",
    "analysis_trigger_min_chars",
    "default_run_rounds",
    "default_scroll_lines",
    "default_scroll_tick_px",
    "schedule_interval_sec_default",
}

INTEGRATION_SETTINGS_META = {
    "telegram_chat_id": {
        "label": "Telegram Chat ID",
        "description": "推送目标 Chat ID（可为群组或频道）。",
        "group": "telegram",
        "sensitive": False,
        "default": TELEGRAM_CHAT_ID,
    },
    "telegram_bot_token": {
        "label": "Telegram Bot Token",
        "description": "敏感字段，前端仅显示马赛克，不回传明文。",
        "group": "telegram",
        "sensitive": True,
        "default": TELEGRAM_BOT_TOKEN,
    },
    "upload_endpoint": {
        "label": "上传接口 URL",
        "description": "Chrome 扩展与 run-sequence 上报地址，须可被解析为 URL（通常以 /upload 结尾）。",
        "group": "server",
        "sensitive": False,
        "default": DEFAULT_UPLOAD_ENDPOINT,
    },
}

_OPENAI_STORE_KEYS = ("openai_baseurl", "openai_model", "openai_key")
_SENSITIVE_INTEGRATION_MASK_KEYS = frozenset({"openai_key", "telegram_bot_token"})
_INTEGRATION_LOAD_KEYS = frozenset(INTEGRATION_SETTINGS_META) | frozenset(_OPENAI_STORE_KEYS)

RUNTIME_SETTINGS_META = {
    "analysis_max_tweets_hard": {
        "label": "分析单次最多推文数",
        "description": "限制每次分析装载的最大推文数，保存后对后续分析立即生效。",
        "min": 20,
        "max": 1000,
        "default": ANALYSIS_MAX_TWEETS_HARD,
    },
    "analysis_max_chars": {
        "label": "分析单次最大字符预算",
        "description": "限制每次分析输入的最大字符数，保存后对后续分析立即生效。",
        "min": 500,
        "max": 500000,
        "default": ANALYSIS_MAX_CHARS,
    },
    "analysis_timeout_sec": {
        "label": "大模型单次请求超时（秒）",
        "description": "调用 chat/completions 时整次 HTTP 等待上限（含连接与读响应）；慢模型或大输出可调大，保存后立即生效。",
        "min": 30,
        "max": 7200,
        "default": ANALYSIS_TIMEOUT_SEC,
    },
    "analysis_poll_sec": {
        "label": "分析轮询间隔（秒）",
        "description": "修改后会重置 analysis scheduler 的轮询间隔。",
        "min": 30,
        "max": 86400,
        "default": ANALYSIS_POLL_SEC,
    },
    "analysis_trigger_min_tweets": {
        "label": "分析触发最少推文数",
        "description": "达到这个可分析推文数时，收集完成后会触发分析判断。",
        "min": 1,
        "max": 1000,
        "default": ANALYSIS_TRIGGER_MIN_TWEETS,
    },
    "analysis_trigger_min_chars": {
        "label": "分析触发最少字符数",
        "description": "达到这个字符预算时，收集完成后会触发分析判断。",
        "min": 100,
        "max": 200000,
        "default": ANALYSIS_TRIGGER_MIN_CHARS,
    },
    "default_run_rounds": {
        "label": "默认 run-sequence 轮数",
        "description": "用于页面和接口默认值，保存后立即生效。",
        "min": 1,
        "max": MAX_RUN_ROUNDS,
        "default": DEFAULT_RUN_ROUNDS,
    },
    "default_scroll_lines": {
        "label": "默认滚动行数",
        "description": "用于 run-sequence 默认滚动行数，保存后立即生效。",
        "min": 1,
        "max": MAX_SCROLL_LINES,
        "default": DEFAULT_SCROLL_LINES,
    },
    "default_scroll_tick_px": {
        "label": "默认每行像素",
        "description": "插件滚动模式下每行对应像素，保存后立即生效。",
        "min": 1,
        "max": 1000,
        "default": DEFAULT_SCROLL_TICK_PX,
    },
    "default_after_open_delay_sec": {
        "label": "默认打开首页后等待秒数",
        "description": "run-sequence 打开 x.com/home 后的默认等待时长，保存后立即生效。",
        "min": 0,
        "max": MAX_AFTER_OPEN_DELAY_SEC,
        "default": DEFAULT_AFTER_OPEN_DELAY_SEC,
    },
    "default_close_task_timeout_sec": {
        "label": "默认关标签任务超时（秒）",
        "description": "run-sequence 中 close_tabs 任务的默认等待上限，保存后立即生效。",
        "min": 1,
        "max": MAX_TASK_TIMEOUT_SEC,
        "default": DEFAULT_CLOSE_TASK_TIMEOUT_SEC,
    },
    "default_capture_task_timeout_sec": {
        "label": "默认抓取任务超时（秒）",
        "description": "run-sequence 中 capture 与 plugin scroll 任务的默认等待上限，保存后立即生效。",
        "min": 1,
        "max": MAX_TASK_TIMEOUT_SEC,
        "default": DEFAULT_CAPTURE_TASK_TIMEOUT_SEC,
    },
    "schedule_interval_sec_default": {
        "label": "默认定时间隔（秒）",
        "description": "用于 schedule 页面默认值和未显式传 intervalSec 时的默认间隔。",
        "min": 60,
        "max": 86400,
        "default": SCHEDULE_INTERVAL_SEC_DEFAULT,
    },
    "http_listen_port": {
        "label": "HTTP 监听端口",
        "description": "本机 Flask 监听端口；保存后需重启进程生效。",
        "min": 1024,
        "max": 65535,
        "default": HTTP_LISTEN_PORT,
    },
}

def now_ms() -> int:
    return int(time.time() * 1000)


def _is_reloader_child_process() -> bool:
    return os.environ.get("WERKZEUG_RUN_MAIN") == "true"


def _site_nav_html(active: str) -> str:
    """全站主导航：分段控件式 Tab，当前页 aria-current + 高亮样式。"""

    def tab(href: str, key: str, label: str) -> str:
        is_on = active == key
        cls = "site-nav-tab" + (" site-nav-tab-active" if is_on else "")
        cur = ' aria-current="page"' if is_on else ""
        return f'<a href="{href}" class="{cls}"{cur}>{html.escape(label)}</a>'

    return (
        '<div class="topbar"><nav class="site-nav" aria-label="主导航">'
        '<div class="site-nav-brand">x-agent v1</div>'
        '<div class="site-nav-links site-nav-tabs" aria-label="主要页面">'
        + tab("/schedule", "schedule", "操作")
        + tab("/", "data", "数据")
        + tab("/analysis", "analysis", "分析")
        + tab("/settings", "settings", "设置")
        + "</div></nav></div>"
    )


def _ensure_settings_db_schema() -> None:
    ensure_settings_db_schema(SETTINGS_DB_PATH)


def _coerce_runtime_setting(key: str, raw: Any) -> int:
    meta = RUNTIME_SETTINGS_META[key]
    default = int(meta["default"])
    min_v = int(meta["min"])
    max_v = int(meta["max"])
    if raw is None or isinstance(raw, bool):
        return max(min_v, min(max_v, default))
    try:
        value = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return max(min_v, min(max_v, default))
    return max(min_v, min(max_v, value))


def _snapshot_runtime_settings() -> Dict[str, int]:
    with _runtime_settings_lock:
        return {
            "analysis_max_tweets_hard": ANALYSIS_MAX_TWEETS_HARD,
            "analysis_max_chars": ANALYSIS_MAX_CHARS,
            "analysis_timeout_sec": ANALYSIS_TIMEOUT_SEC,
            "analysis_poll_sec": ANALYSIS_POLL_SEC,
            "analysis_trigger_min_tweets": ANALYSIS_TRIGGER_MIN_TWEETS,
            "analysis_trigger_min_chars": ANALYSIS_TRIGGER_MIN_CHARS,
            "default_run_rounds": DEFAULT_RUN_ROUNDS,
            "default_scroll_lines": DEFAULT_SCROLL_LINES,
            "default_scroll_tick_px": DEFAULT_SCROLL_TICK_PX,
            "default_after_open_delay_sec": DEFAULT_AFTER_OPEN_DELAY_SEC,
            "default_close_task_timeout_sec": DEFAULT_CLOSE_TASK_TIMEOUT_SEC,
            "default_capture_task_timeout_sec": DEFAULT_CAPTURE_TASK_TIMEOUT_SEC,
            "schedule_interval_sec_default": SCHEDULE_INTERVAL_SEC_DEFAULT,
            "http_listen_port": HTTP_LISTEN_PORT,
        }


def _snapshot_integration_settings() -> Dict[str, str]:
    with _integration_settings_lock:
        return {
            "openai_baseurl": OPENAI_BASEURL,
            "openai_model": OPENAI_MODEL,
            "openai_key": OPENAI_KEY,
            "telegram_chat_id": TELEGRAM_CHAT_ID,
            "telegram_bot_token": TELEGRAM_BOT_TOKEN,
            "upload_endpoint": DEFAULT_UPLOAD_ENDPOINT,
        }


def _masked_integration_settings() -> Dict[str, Dict[str, Any]]:
    current = _snapshot_integration_settings()
    masked: Dict[str, Dict[str, Any]] = {}
    for key, value in current.items():
        val_str = str(value or "")
        is_sensitive = key in _SENSITIVE_INTEGRATION_MASK_KEYS
        masked[key] = {
            "value": SENSITIVE_MASK if (is_sensitive and val_str) else val_str,
            "configured": bool(val_str),
            "sensitive": is_sensitive,
        }
    return masked


def _apply_integration_settings(new_values: Dict[str, Any]) -> Dict[str, Any]:
    global OPENAI_BASEURL, OPENAI_MODEL, OPENAI_KEY, TELEGRAM_CHAT_ID, TELEGRAM_BOT_TOKEN, DEFAULT_UPLOAD_ENDPOINT

    current = _snapshot_integration_settings()
    resolved = dict(current)
    changed_keys: List[str] = []

    for key in INTEGRATION_SETTINGS_META:
        if key not in new_values:
            continue
        raw = new_values.get(key)
        if raw is None:
            continue
        value = str(raw).strip()
        if not value:
            continue
        if INTEGRATION_SETTINGS_META[key].get("sensitive") and value == SENSITIVE_MASK:
            continue
        if value != current.get(key, ""):
            resolved[key] = value
            changed_keys.append(key)

    for key in _OPENAI_STORE_KEYS:
        if key not in new_values:
            continue
        raw = new_values.get(key)
        if raw is None:
            continue
        value = str(raw).strip()
        if key == "openai_key" and value == SENSITIVE_MASK:
            continue
        if value != str(current.get(key, "") or "").strip():
            resolved[key] = value
            changed_keys.append(key)

    with _integration_settings_lock:
        OPENAI_BASEURL = resolved["openai_baseurl"]
        OPENAI_MODEL = resolved["openai_model"]
        OPENAI_KEY = resolved["openai_key"]
        TELEGRAM_CHAT_ID = resolved["telegram_chat_id"]
        TELEGRAM_BOT_TOKEN = resolved["telegram_bot_token"]
        DEFAULT_UPLOAD_ENDPOINT = resolved["upload_endpoint"]

    return {
        "current": _masked_integration_settings(),
        "changedKeys": changed_keys,
    }


def _restart_analysis_scheduler_if_running() -> bool:
    thread = None
    with _analysis_schedule_lock:
        if _analysis_schedule_state.thread is not None and _analysis_schedule_state.thread.is_alive():
            thread = _analysis_schedule_state.thread
            _analysis_schedule_stop.set()
    if thread is not None and thread.is_alive():
        thread.join(timeout=5)
    if thread is not None:
        with _analysis_schedule_lock:
            _analysis_schedule_state.thread = None
            _analysis_schedule_state.next_due_unix = 0.0
        _ensure_analysis_schedule_started()
        return True
    with _analysis_schedule_lock:
        _analysis_schedule_state.interval_sec = ANALYSIS_POLL_SEC
        _analysis_schedule_state.next_due_unix = time.time() + ANALYSIS_POLL_SEC
    return False


def _apply_runtime_settings(new_values: Dict[str, Any]) -> Dict[str, Any]:
    global ANALYSIS_MAX_TWEETS_HARD, ANALYSIS_MAX_CHARS, ANALYSIS_TIMEOUT_SEC
    global ANALYSIS_POLL_SEC, ANALYSIS_TRIGGER_MIN_TWEETS, ANALYSIS_TRIGGER_MIN_CHARS
    global DEFAULT_RUN_ROUNDS, DEFAULT_SCROLL_LINES, DEFAULT_SCROLL_TICK_PX
    global DEFAULT_AFTER_OPEN_DELAY_SEC, DEFAULT_CLOSE_TASK_TIMEOUT_SEC, DEFAULT_CAPTURE_TASK_TIMEOUT_SEC
    global SCHEDULE_INTERVAL_SEC_DEFAULT
    global HTTP_LISTEN_PORT

    current = _snapshot_runtime_settings()
    resolved = {
        key: _coerce_runtime_setting(key, new_values.get(key, current[key]))
        for key in RUNTIME_SETTINGS_META
    }
    changed = {
        key: value
        for key, value in resolved.items()
        if current.get(key) != value
    }

    with _runtime_settings_lock:
        ANALYSIS_MAX_TWEETS_HARD = resolved["analysis_max_tweets_hard"]
        ANALYSIS_MAX_CHARS = resolved["analysis_max_chars"]
        ANALYSIS_TIMEOUT_SEC = resolved["analysis_timeout_sec"]
        ANALYSIS_POLL_SEC = resolved["analysis_poll_sec"]
        ANALYSIS_TRIGGER_MIN_TWEETS = resolved["analysis_trigger_min_tweets"]
        ANALYSIS_TRIGGER_MIN_CHARS = resolved["analysis_trigger_min_chars"]
        DEFAULT_RUN_ROUNDS = resolved["default_run_rounds"]
        DEFAULT_SCROLL_LINES = resolved["default_scroll_lines"]
        DEFAULT_SCROLL_TICK_PX = resolved["default_scroll_tick_px"]
        DEFAULT_AFTER_OPEN_DELAY_SEC = resolved["default_after_open_delay_sec"]
        DEFAULT_CLOSE_TASK_TIMEOUT_SEC = resolved["default_close_task_timeout_sec"]
        DEFAULT_CAPTURE_TASK_TIMEOUT_SEC = resolved["default_capture_task_timeout_sec"]
        SCHEDULE_INTERVAL_SEC_DEFAULT = resolved["schedule_interval_sec_default"]
        HTTP_LISTEN_PORT = resolved["http_listen_port"]
        _analysis_schedule_state.interval_sec = ANALYSIS_POLL_SEC

    actions: List[str] = []
    if "analysis_poll_sec" in changed:
        restarted = _restart_analysis_scheduler_if_running()
        actions.append("restarted-analysis-scheduler" if restarted else "updated-analysis-scheduler-interval")

    return {
        "current": _snapshot_runtime_settings(),
        "changed": changed,
        "actions": actions,
    }


def _load_runtime_settings_from_store() -> Dict[str, int]:
    _ensure_settings_db_schema()
    stored = load_settings(SETTINGS_DB_PATH)
    return _apply_runtime_settings(stored)["current"]


def _load_integration_settings_from_store() -> Dict[str, Dict[str, Any]]:
    _ensure_settings_db_schema()
    stored = load_settings(SETTINGS_DB_PATH)
    filtered = {k: stored[k] for k in _INTEGRATION_LOAD_KEYS if k in stored}
    result = _apply_integration_settings(filtered)
    _load_openai_provider_catalog_from_store(stored.get(OPENAI_PROVIDER_CATALOG_SETTINGS_KEY))
    return result["current"]


def _snapshot_openai_provider_catalog_for_store() -> List[Dict[str, Any]]:
    with _integration_settings_lock:
        return [dict(x) for x in _openai_provider_catalog]


def _load_openai_provider_catalog_from_store(raw: Any) -> None:
    global _openai_provider_catalog
    entries: List[Dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            norm = normalize_catalog_entry_for_storage(item)
            if norm:
                entries.append(norm)
    with _integration_settings_lock:
        _openai_provider_catalog = entries


def _persist_openai_provider_catalog_to_store() -> None:
    _ensure_settings_db_schema()
    save_settings(
        SETTINGS_DB_PATH,
        {OPENAI_PROVIDER_CATALOG_SETTINGS_KEY: _snapshot_openai_provider_catalog_for_store()},
        updated_at=_now_utc_iso(),
    )


def _catalog_has_entries() -> bool:
    with _integration_settings_lock:
        return len(_openai_provider_catalog) > 0


def _resolve_active_catalog_provider_id() -> Optional[str]:
    ab = normalize_llm_baseurl(OPENAI_BASEURL)
    ak = normalize_catalog_key(OPENAI_KEY)
    if not ab or not ak:
        return None
    with _integration_settings_lock:
        for e in _openai_provider_catalog:
            if normalize_llm_baseurl(str(e.get("baseurl") or "")) == ab and normalize_catalog_key(str(e.get("key") or "")) == ak:
                return str(e.get("id") or "") or None
    return None


def _llm_providers_resolved() -> List[Dict[str, str]]:
    """catalog 非空时仅用当前 openai_* 三字段；否则仅单组三字段。"""
    if _catalog_has_entries():
        return [
            {
                "baseurl": str(OPENAI_BASEURL or "").strip(),
                "key": str(OPENAI_KEY or "").strip(),
                "model": str(OPENAI_MODEL or "").strip(),
            }
        ]
    return [{"baseurl": OPENAI_BASEURL, "key": OPENAI_KEY, "model": OPENAI_MODEL}]


def _reconcile_active_llm_after_catalog_change() -> None:
    """删除或变更 catalog 后：若当前三字段不再匹配任一条目，则回退到剩余首条或清空。"""
    if not _catalog_has_entries():
        _apply_integration_settings(
            {
                "openai_baseurl": "",
                "openai_key": "",
                "openai_model": "",
            }
        )
        save_settings(
            SETTINGS_DB_PATH,
            _snapshot_integration_settings(),
            updated_at=_now_utc_iso(),
        )
        return
    if _resolve_active_catalog_provider_id() is not None:
        return
    with _integration_settings_lock:
        first = _openai_provider_catalog[0] if _openai_provider_catalog else None
    if not first:
        return
    models = first.get("models") if isinstance(first.get("models"), list) else []
    model0 = str(models[0]) if models else str(OPENAI_MODEL or "")
    _apply_integration_settings(
        {
            "openai_baseurl": str(first.get("baseurl") or ""),
            "openai_key": str(first.get("key") or ""),
            "openai_model": model0,
        }
    )
    save_settings(
        SETTINGS_DB_PATH,
        _snapshot_integration_settings(),
        updated_at=_now_utc_iso(),
    )


_analysis_prompt_pack: Dict[str, Any] = factory_prompt_pack()


def _snapshot_analysis_prompt_pack() -> Dict[str, Any]:
    with _analysis_prompt_lock:
        return deepcopy(_analysis_prompt_pack)


def _load_analysis_prompt_pack_from_store() -> None:
    global _analysis_prompt_pack
    _ensure_settings_db_schema()
    stored = load_settings(SETTINGS_DB_PATH)
    raw = stored.get(ANALYSIS_PROMPT_PACK_SETTINGS_KEY)
    normalized = normalize_prompt_pack(raw)
    errors, _warnings = validate_prompt_pack(normalized)
    if errors:
        normalized = factory_prompt_pack()
    with _analysis_prompt_lock:
        _analysis_prompt_pack = deepcopy(normalized)


def _try_apply_analysis_prompt_pack(pack: Dict[str, Any]) -> Tuple[bool, List[str], List[str]]:
    normalized = normalize_prompt_pack(pack)
    errors, warnings = validate_prompt_pack(normalized)
    if errors:
        return False, errors, warnings
    global _analysis_prompt_pack
    with _analysis_prompt_lock:
        _analysis_prompt_pack = deepcopy(normalized)
    return True, [], warnings


_load_runtime_settings_from_store()
_load_integration_settings_from_store()
_load_analysis_prompt_pack_from_store()


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _snapshot_run_sequence_schedule_store_payload() -> Dict[str, Any]:
    with _schedule_lock:
        return {
            "enabled": bool(_run_sequence_schedule_state.enabled),
            "intervalSec": int(_run_sequence_schedule_state.interval_sec or 0),
            "immediateFirstRun": bool(_run_sequence_schedule_state.last_immediate),
            "templateBody": dict(_run_sequence_schedule_state.template_body),
            "nextDueUnix": float(_run_sequence_schedule_state.next_due_unix or 0.0),
            "lastRunAt": str(_run_sequence_schedule_state.last_run_at_iso or ""),
            "lastError": str(_run_sequence_schedule_state.last_error or ""),
        }


def _persist_run_sequence_schedule_state() -> Dict[str, Any]:
    payload = _snapshot_run_sequence_schedule_store_payload()
    _ensure_settings_db_schema()
    save_settings(
        SETTINGS_DB_PATH,
        {RUN_SEQUENCE_SCHEDULE_SETTINGS_KEY: payload},
        updated_at=_now_utc_iso(),
    )
    return payload


def _load_run_sequence_schedule_store_payload() -> Dict[str, Any]:
    _ensure_settings_db_schema()
    stored = load_settings(SETTINGS_DB_PATH)
    payload = stored.get(RUN_SEQUENCE_SCHEDULE_SETTINGS_KEY)
    return payload if isinstance(payload, dict) else {}


def _restore_run_sequence_schedule_from_store() -> bool:
    """
    从设置库恢复定时任务状态。

    - enabled=true：按持久化的 nextDueUnix 规则启动后台线程（与原先一致）。
    - enabled=false：只把 intervalSec / templateBody / 上次运行元数据载入内存，不启动线程。
      这样用户停止定时后重启进程，手动 /run-sequence 与调度页仍能看到上次保存的参数。
    """
    stored = _load_run_sequence_schedule_store_payload()
    if not stored:
        return False

    interval_sec = _bound_int(
        stored.get("intervalSec"),
        SCHEDULE_INTERVAL_SEC_DEFAULT,
        min_v=60,
        max_v=86400,
    )
    template_body_raw = stored.get("templateBody")
    template_body = dict(template_body_raw) if isinstance(template_body_raw, dict) else {}
    remembered_immediate = _coerce_bool(stored.get("immediateFirstRun"), default=False)
    last_run_at_iso = str(stored.get("lastRunAt") or "")
    last_error = str(stored.get("lastError") or "")

    if not _coerce_bool(stored.get("enabled"), default=False):
        with _schedule_lock:
            _run_sequence_schedule_state.enabled = False
            _run_sequence_schedule_state.next_due_unix = 0.0
            _run_sequence_schedule_state.interval_sec = interval_sec
            _run_sequence_schedule_state.template_body = dict(template_body)
            _run_sequence_schedule_state.last_immediate = remembered_immediate
            _run_sequence_schedule_state.last_run_at_iso = last_run_at_iso
            _run_sequence_schedule_state.last_error = last_error
        return True

    try:
        stored_due_unix = float(stored.get("nextDueUnix") or 0.0)
    except (TypeError, ValueError):
        stored_due_unix = 0.0

    now_unix = time.time()
    if stored_due_unix <= 0:
        restored_due_unix = now_unix + interval_sec
    elif stored_due_unix > now_unix:
        restored_due_unix = stored_due_unix
    elif (now_unix - stored_due_unix) <= RUN_SEQUENCE_SCHEDULE_RESTORE_GRACE_SEC:
        restored_due_unix = now_unix
    else:
        restored_due_unix = now_unix + interval_sec

    start_run_sequence_schedule(
        schedule_lock=_schedule_lock,
        schedule_stop=_schedule_stop,
        schedule_state=_run_sequence_schedule_state,
        interval_sec=interval_sec,
        immediate_first=False,
        template_body=template_body,
        thread_factory=threading.Thread,
        schedule_loop=_schedule_run_sequence_loop,
        resolve_start_due=resolve_schedule_start_due,
        utc_iso_from_timestamp=_utc_iso_z_from_timestamp,
        explicit_next_due_unix=restored_due_unix,
        persist_state=_persist_run_sequence_schedule_state,
    )
    with _schedule_lock:
        _run_sequence_schedule_state.last_immediate = remembered_immediate
        _run_sequence_schedule_state.last_run_at_iso = last_run_at_iso
        _run_sequence_schedule_state.last_error = last_error
    _persist_run_sequence_schedule_state()
    return True


def _utc_iso_z_from_timestamp(ts: float) -> str:
    if ts <= 0:
        return ""
    return utc_iso_z_from_timestamp(ts)


def _iso_to_unix(raw: Optional[str]) -> float:
    return iso_to_unix(raw)


def _bump_schedule_next_due_if_running() -> None:
    """立即执行成功后：若定时线程在跑，将下次触发推迟到「当前时刻 + 间隔」。"""
    with _schedule_lock:
        if _run_sequence_schedule_state.thread is not None and _run_sequence_schedule_state.thread.is_alive():
            _run_sequence_schedule_state.next_due_unix = time.time() + _run_sequence_schedule_state.interval_sec
    _persist_run_sequence_schedule_state()


def utf16_code_unit_length(s: str) -> int:
    """与 JavaScript String.prototype.length 一致（UTF-16 码元个数）。"""
    n = 0
    for ch in s:
        n += 2 if ord(ch) > 0xFFFF else 1
    return n


def _normalize_task_id(raw_id: Any) -> Optional[int]:
    if isinstance(raw_id, bool):
        return None
    if isinstance(raw_id, int):
        return raw_id
    if isinstance(raw_id, float):
        return int(raw_id)
    if isinstance(raw_id, str) and raw_id.isdigit():
        return int(raw_id)
    return None


def create_task(task_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return create_task_state(
        _agent_runtime_state,
        task_lock=task_lock,
        task_type=task_type,
        payload=payload,
        now_ms=now_ms,
        dispatch_task_to_agent=_dispatch_task_to_agent,
    )


def pop_pending_task() -> Optional[Dict[str, Any]]:
    return pop_pending_task_state(_agent_runtime_state, task_lock=task_lock)


def save_task_result(task_id: int, result: Dict[str, Any]) -> None:
    save_task_result_state(_agent_runtime_state, task_lock=task_lock, task_id=task_id, result=result)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _set_agent_seen() -> None:
    set_agent_seen_state(_agent_runtime_state, now_unix=time.time(), now_iso=_utc_now_iso())


def _set_agent_connection(ws: Any, connection_id: str) -> None:
    set_agent_connection_state(
        _agent_runtime_state,
        agent_ws_lock=_agent_ws_lock,
        ws=ws,
        connection_id=connection_id,
        now_iso=_utc_now_iso(),
        now_unix=time.time(),
    )


def _clear_agent_connection(connection_id: Optional[str], error_message: str = "") -> None:
    clear_agent_connection_state(
        _agent_runtime_state,
        agent_ws_lock=_agent_ws_lock,
        connection_id=connection_id,
        error_message=error_message,
    )


def _get_agent_ws_status() -> Dict[str, Any]:
    return get_agent_ws_status_state(
        _agent_runtime_state,
        agent_ws_lock=_agent_ws_lock,
        stale_after_sec=AGENT_WS_STALE_AFTER_SEC,
        heartbeat_interval_sec=AGENT_WS_HEARTBEAT_INTERVAL_SEC,
        now_unix=time.time(),
        format_datetime_local=_format_datetime_local,
    )


def _dispatch_task_to_agent(task: Dict[str, Any]) -> bool:
    return dispatch_task_to_agent_state(
        _agent_runtime_state,
        agent_ws_lock=_agent_ws_lock,
        agent_ws_send_lock=_agent_ws_send_lock,
        task=task,
        clear_agent_connection=_clear_agent_connection,
    )


def _flush_pending_task_to_agent() -> None:
    flush_pending_task_to_agent_state(
        _agent_runtime_state,
        task_lock=task_lock,
        dispatch_task_to_agent=_dispatch_task_to_agent,
    )


def _agent_ws_hello_payload() -> Dict[str, Any]:
    return build_server_hello_payload(
        heartbeat_interval_sec=AGENT_WS_HEARTBEAT_INTERVAL_SEC,
        server_time=_utc_now_iso(),
    )


def _set_agent_client_info(client: str, version: str) -> None:
    with _agent_ws_lock:
        _agent_runtime_state.ws_client = client
        _agent_runtime_state.ws_version = version


def _require_agent_connected():
    agent = _get_agent_ws_status()
    if agent.get("connected"):
        return None
    return (
        jsonify(
            {
                "ok": False,
                "error": "Chrome 扩展 WebSocket 未连接，当前不可操作。",
                "agent": agent,
            }
        ),
        409,
    )


@sock.route("/ws/agent")
def ws_agent(ws):
    connection_id = str(now_ms())

    def _send_json(payload: Dict[str, Any]) -> None:
        with _agent_ws_send_lock:
            ws.send(json.dumps(payload, ensure_ascii=False))

    serve_agent_ws(
        ws,
        connection_id=connection_id,
        hello_payload=_agent_ws_hello_payload(),
        send_json=_send_json,
        set_agent_connection=_set_agent_connection,
        clear_agent_connection=lambda conn_id, message: _clear_agent_connection(conn_id, message or None),
        handle_payload=lambda payload: handle_agent_ws_payload(
            payload,
            now_iso=_utc_now_iso,
            set_agent_seen=_set_agent_seen,
            set_client_info=_set_agent_client_info,
            send_json=_send_json,
            flush_pending_task_to_agent=_flush_pending_task_to_agent,
            normalize_task_id=_normalize_task_id,
            save_task_result=save_task_result,
        ),
    )


def _bound_int(raw: Any, default: int, *, min_v: int, max_v: int) -> int:
    """从 JSON 等读取整数，非法或越界时钳制到 [min_v, max_v]。"""
    if raw is None or isinstance(raw, bool):
        return max(min_v, min(max_v, default))
    try:
        if isinstance(raw, str):
            s = raw.strip()
            if not s:
                return max(min_v, min(max_v, default))
            n = int(float(s))
        else:
            n = int(raw)
    except (TypeError, ValueError):
        return max(min_v, min(max_v, default))
    return max(min_v, min(max_v, n))


def _coerce_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off", ""):
            return False
    return default


def wait_task_done(task_id: int, timeout_seconds: int = 30, *, task_type: str = "task") -> Dict[str, Any]:
    return wait_task_done_state(
        _agent_runtime_state,
        task_lock=task_lock,
        task_id=task_id,
        timeout_seconds=timeout_seconds,
        task_type=task_type,
        sleep=time.sleep,
        now_unix=time.time,
    )


def clean_primary_column_html(html: str) -> str:
    html = html or ""
    html = remove_aria_labelledby_by_replace(html)
    soup = BeautifulSoup(f"<root>{html}</root>", "html.parser")
    root = soup.find("root")
    if root is None:
        return ""

    for svg in root.find_all("svg"):
        svg.decompose()

    removed = True
    while removed:
        removed = False
        for el in list(root.find_all(True)):
            if not el.get_text(strip=True):
                el.decompose()
                removed = True

    return root.decode_contents()


def remove_aria_labelledby_by_replace(html: str) -> str:
    import re

    pattern = re.compile(r"""\saria-labelledby(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>"']+))?""", re.I)
    return pattern.sub("", html)


def _article_has_ad_marker(article: Tag) -> bool:
    for span in article.find_all("span"):
        if normalize_whitespace(span.get_text(" ", strip=True)) != "廣告":
            continue
        if len(list(span.stripped_strings)) != 1:
            continue
        return True
    return False


def extract_tweet_rows_from_cleaned_html(html: str) -> List[Dict[str, str]]:
    """从清洗后的 primary column HTML 解析推文行（不入库无 tweet_id 的噪声）。"""
    soup = BeautifulSoup(f"<root>{html}</root>", "html.parser")
    root = soup.find("root")
    if root is None:
        return []

    rows: List[Dict[str, str]] = []
    for article in root.find_all("article"):
        if _article_has_ad_marker(article):
            continue

        detail_link = None
        for a in article.find_all("a"):
            href = a.get("href", "")
            has_time = a.find("time", attrs={"datetime": True}) is not None
            if has_time and re.match(r"^/[^/]+/status/\d+$", href):
                detail_link = a
                break

        href = detail_link.get("href", "") if detail_link else ""
        detail_url = f"https://x.com{href}" if href else ""
        handle, tweet_id = extract_handle_and_id(href)
        time_el = detail_link.find("time", attrs={"datetime": True}) if detail_link else None
        dt = time_el.get("datetime", "") if time_el else ""

        text_el = article.find(attrs={"data-testid": "tweetText"})
        content, content_html = extract_tweet_content(text_el, normalize_whitespace=normalize_whitespace)
        if not content:
            content = normalize_whitespace(article.get_text(" ", strip=True))

        rows.append(
            {
                "tweet_id": tweet_id,
                "handle": handle,
                "tweet_datetime": dt,
                "url": detail_url or "",
                "content": content,
                "content_html": content_html,
            }
        )
    return rows


def _ensure_analysis_db_schema() -> None:
    global _analysis_db_initialized
    with _analysis_db_init_lock:
        if _analysis_db_initialized:
            return
        ensure_analysis_db_schema_repo(ANALYSIS_DB_PATH)
        _analysis_db_initialized = True


def _ensure_airdrop_publish_db_schema() -> None:
    ensure_airdrop_publish_db_schema_repo(AIRDROP_PUBLISH_DB_PATH)


def _airdrop_publish_now_iso() -> str:
    return datetime.utcnow().isoformat() + "Z"


def _airdrop_rank_payload_for_store(applied: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "recommended_count",
        "ranked_indices",
        "selected_indices",
        "selected_items",
        "overall_note",
        "per_rank_notes",
    )
    return {k: applied[k] for k in keys if k in applied}


def _airdrop_merge_draft_display_text(draft: Dict[str, Any]) -> str:
    """将 main/thread/tags 拼成与前端展示一致的完整正文。"""
    parts: List[str] = []
    main = str(draft.get("main_tweet") or "").strip()
    if main:
        parts.append(main)
    th = draft.get("thread")
    if isinstance(th, list):
        for line in th:
            s = str(line or "").strip()
            if s:
                parts.append(s)
    tags = str(draft.get("hashtags_line") or "").strip()
    if tags:
        parts.append(tags)
    return "\n\n".join(parts)


def _airdrop_draft_payload_for_store(draft: Dict[str, Any]) -> Dict[str, Any]:
    ft = str(draft.get("full_text") or "").strip()
    if ft:
        out: Dict[str, Any] = {"full_text": ft}
        variants = draft.get("variants")
        if isinstance(variants, list):
            out["variants"] = variants
            out["selected_variant_index"] = draft.get("selected_variant_index", 0)
        return out
    th = draft.get("thread")
    if not isinstance(th, list):
        th = []
    base = {
        "main_tweet": str(draft.get("main_tweet") or ""),
        "thread": [str(x) for x in th],
        "hashtags_line": str(draft.get("hashtags_line") or ""),
        "style": str(draft.get("style") or ""),
        "ai_taste_score": draft.get("ai_taste_score"),
        "ai_taste_notes": str(draft.get("ai_taste_notes") or ""),
        "needs_rewrite": bool(draft.get("needs_rewrite")),
    }
    merged = _airdrop_merge_draft_display_text(base).strip()
    if merged:
        base["full_text"] = merged
    variants = draft.get("variants")
    if isinstance(variants, list):
        base["variants"] = variants
        base["selected_variant_index"] = draft.get("selected_variant_index", 0)
    return base


def _ensure_db_schema() -> None:
    global _db_initialized
    with _db_init_lock:
        if _db_initialized:
            return
        ensure_ingest_db_schema_repo(
            DB_PATH,
            baseline_at=datetime.utcnow().isoformat() + "Z",
        )
        _db_initialized = True


def ingest_tweet_rows_to_sqlite(metadata: Dict[str, Any], rows: List[Dict[str, str]]) -> Dict[str, Any]:
    """写入 SQLite：按 tweet_id 主键去重；已存在则更新内容与 last_updated_at，保留 first_seen_at。"""
    _ensure_db_schema()
    now_iso = datetime.utcnow().isoformat() + "Z"
    return ingest_tweet_rows(DB_PATH, metadata, rows, now_iso=now_iso)


def ingest_cleaned_html_to_sqlite(metadata: Dict[str, Any], cleaned_html: str) -> Dict[str, Any]:
    """写入 SQLite：按 tweet_id 主键去重；已存在则更新内容与 last_updated_at，保留 first_seen_at。"""
    rows = extract_tweet_rows_from_cleaned_html(cleaned_html)
    return ingest_tweet_rows_to_sqlite(metadata, rows)


def extract_handle_and_id(href: str) -> tuple[str, str]:
    import re

    m = re.match(r"^/([^/]+)/status/(\d+)$", href or "")
    if not m:
        return "", ""
    return m.group(1), m.group(2)


def normalize_whitespace(text: str) -> str:
    normalized = (text or "").replace("\\r", " ").replace("\\n", " ").replace("\\t", " ")
    return " ".join(normalized.split())


def _build_analysis_input(metadata: Dict[str, Any], rows: List[Dict[str, str]]) -> Dict[str, Any]:
    return build_analysis_input(
        metadata,
        rows,
        max_tweets_hard=ANALYSIS_MAX_TWEETS_HARD,
        max_chars=ANALYSIS_MAX_CHARS,
        normalize_whitespace=normalize_whitespace,
    )



def _analysis_user_prompt(input_payload: Dict[str, Any], metadata: Dict[str, Any]) -> str:
    pack = _snapshot_analysis_prompt_pack()
    prof = resolve_profile_for_metadata(pack, metadata)
    tpl = str(prof.get("userTemplate") or "").strip()
    if not tpl:
        return build_analysis_user_prompt(input_payload)
    try:
        return render_user_prompt(tpl, input_payload)
    except ValueError:
        return build_analysis_user_prompt(input_payload)



def _llm_integration_ready() -> bool:
    """与 _call_analysis_model 使用同一套 provider 解析逻辑，至少一组含 baseurl + key 才视为已配置。"""
    for p in _llm_providers_resolved():
        base = str((p or {}).get("baseurl") or "").strip()
        key = str((p or {}).get("key") or "").strip()
        if base and key:
            return True
    return False


def _call_analysis_model(prompt_text: str, metadata: Dict[str, Any]) -> tuple[Dict[str, Any], str]:
    providers = _llm_providers_resolved()
    pack = _snapshot_analysis_prompt_pack()
    prof = resolve_profile_for_metadata(pack, metadata)
    system_prompt = str(prof.get("systemPrompt") or "").strip() or build_analysis_system_prompt()
    localize_system = str(prof.get("localizeSystemPrompt") or "").strip() or build_default_localize_system_prompt()
    return call_analysis_two_stage_with_fallback_client(
        prompt_text=prompt_text,
        providers=providers,
        analysis_timeout_sec=ANALYSIS_TIMEOUT_SEC,
        system_prompt=system_prompt,
        localize_system_prompt=localize_system,
        normalize_report=normalize_analysis_report,
    )


def _call_publish_json_llm(system: str, user: str, *, temperature: float) -> Tuple[Dict[str, Any], str]:
    providers = _llm_providers_resolved()
    return call_json_chat_completion_with_fallback_client(
        system_prompt=system,
        user_prompt=user,
        providers=providers,
        analysis_timeout_sec=ANALYSIS_TIMEOUT_SEC,
        temperature=float(temperature),
    )


def _call_humanize_llm(system: str, user: str, *, temperature: float = 0.45) -> str:
    providers = _llm_providers_resolved()
    raw = call_chat_completion_with_fallback_client(
        system_prompt=system,
        user_prompt=user,
        providers=providers,
        analysis_timeout_sec=ANALYSIS_TIMEOUT_SEC,
        temperature=float(temperature),
    )
    return normalize_humanize_output(raw)


def _parse_airdrop_watchlist_from_analysis_row(row: Any) -> Tuple[List[Dict[str, Any]], str]:
    try:
        report = normalize_analysis_report(json.loads(row["report_json"] or "{}"))
    except json.JSONDecodeError:
        report = normalize_analysis_report({})
    raw_watch = report.get("airdrop_watchlist") or []
    if not isinstance(raw_watch, list):
        raw_watch = []
    watch = [x for x in raw_watch if isinstance(x, dict)]
    summary = str(report.get("executive_summary") or "")
    return watch, summary


def _save_analysis_run(
    *,
    ingest_batch_id: int,
    status: str,
    prompt_text: str,
    input_payload: Dict[str, Any],
    report: Optional[Dict[str, Any]],
    raw_response_text: str,
    error_message: str,
    metadata: Dict[str, Any],
    tweet_count: int,
) -> int:
    _ensure_analysis_db_schema()
    created_at = datetime.utcnow().isoformat() + "Z"
    return save_analysis_run(
        ANALYSIS_DB_PATH,
        ingest_batch_id=ingest_batch_id,
        collection_run_id=str((metadata or {}).get("collectionRunId") or ""),
        created_at=created_at,
        model=OPENAI_MODEL,
        status=status,
        prompt_text=prompt_text,
        input_payload=input_payload,
        report=report,
        raw_response_text=raw_response_text,
        error_message=error_message,
        page_url=str((metadata or {}).get("url") or ""),
        page_title=str((metadata or {}).get("title") or ""),
        tweet_count=tweet_count,
    )


def _update_analysis_run_telegram_result(analysis_run_id: int, telegram_status: str, telegram_error: str) -> None:
    _ensure_analysis_db_schema()
    update_analysis_run_telegram_result_repo(
        ANALYSIS_DB_PATH,
        analysis_run_id=analysis_run_id,
        telegram_status=telegram_status,
        telegram_error=telegram_error,
    )


def _mark_tweets_analyzed(tweet_ids: List[str], analysis_run_id: int) -> int:
    _ensure_db_schema()
    analyzed_at = datetime.utcnow().isoformat() + "Z"
    return mark_tweets_analyzed(
        DB_PATH,
        tweet_ids,
        analysis_run_id,
        analyzed_at=analyzed_at,
    )


def _load_ingest_batch_for_analysis(ingest_batch_id: int, *, only_unanalyzed: bool) -> Optional[Dict[str, Any]]:
    _ensure_db_schema()
    return load_ingest_batch_for_analysis(
        DB_PATH,
        ingest_batch_id,
        only_unanalyzed=only_unanalyzed,
        max_tweets_hard=ANALYSIS_MAX_TWEETS_HARD,
    )


def _load_latest_ingest_batch_for_analysis(*, only_unanalyzed: bool) -> Optional[Dict[str, Any]]:
    _ensure_db_schema()
    return load_latest_ingest_batch_for_analysis(
        DB_PATH,
        only_unanalyzed=only_unanalyzed,
        max_tweets_hard=ANALYSIS_MAX_TWEETS_HARD,
    )


def _load_next_unanalyzed_batch_for_analysis() -> Optional[Dict[str, Any]]:
    _ensure_db_schema()
    return load_next_unanalyzed_batch_for_analysis(
        DB_PATH,
        max_tweets_hard=ANALYSIS_MAX_TWEETS_HARD,
    )


def _normalize_collection_run_id(raw: Any) -> str:
    return normalize_collection_run_id(raw)


def _append_query_params(url: str, params: Dict[str, Any]) -> str:
    return append_query_params(url, params)


def _get_pending_analysis_backlog(collection_run_id: Optional[str] = None) -> Dict[str, Any]:
    return get_pending_analysis_backlog_flow(
        DB_PATH,
        ensure_db_schema=_ensure_db_schema,
        normalize_collection_run_id=_normalize_collection_run_id,
        iso_to_unix=_iso_to_unix,
        collection_run_id=collection_run_id,
    )


def _load_pending_tweets_for_analysis(
    collection_run_id: Optional[str] = None,
    *,
    enforce_char_limit: bool = True,
) -> Optional[Dict[str, Any]]:
    return load_pending_tweets_for_analysis_flow(
        DB_PATH,
        ensure_db_schema=_ensure_db_schema,
        normalize_collection_run_id=_normalize_collection_run_id,
        normalize_whitespace=normalize_whitespace,
        analysis_max_tweets_hard=ANALYSIS_MAX_TWEETS_HARD,
        analysis_max_chars=ANALYSIS_MAX_CHARS,
        collection_run_id=collection_run_id,
        enforce_char_limit=enforce_char_limit,
    )


def _get_analysis_trigger_state(backlog: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return get_analysis_trigger_state(
        backlog or _get_pending_analysis_backlog(),
        now_unix=time.time(),
        trigger_min_tweets=ANALYSIS_TRIGGER_MIN_TWEETS,
        trigger_min_chars=ANALYSIS_TRIGGER_MIN_CHARS,
        schedule_interval_sec=_analysis_schedule_state.interval_sec,
    )


def _telegram_api_request(method: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return telegram_api_request_client(
        bot_token=TELEGRAM_BOT_TOKEN,
        method=method,
        payload=payload,
    )


def _resolve_telegram_chat_id() -> str:
    from x_agent.analysis_clients import resolve_telegram_chat_id

    return resolve_telegram_chat_id(
        configured_chat_id=TELEGRAM_CHAT_ID,
        telegram_api_request=_telegram_api_request,
    )


def _format_analysis_for_telegram(
    *,
    report: Dict[str, Any],
    metadata: Dict[str, Any],
    ingest_batch_id: int,
    analysis_run_id: int,
    tweet_count: int,
) -> str:
    return format_analysis_for_telegram(
        report=report,
        metadata=metadata,
        ingest_batch_id=ingest_batch_id,
        analysis_run_id=analysis_run_id,
        tweet_count=tweet_count,
    )


def _split_telegram_message(text: str, limit: int = 3500) -> List[str]:
    return split_telegram_message(text, limit=limit)


def _push_analysis_to_telegram(
    *,
    report: Dict[str, Any],
    metadata: Dict[str, Any],
    ingest_batch_id: int,
    analysis_run_id: int,
    tweet_count: int,
) -> Dict[str, str]:
    return push_analysis_to_telegram_client(
        bot_token=TELEGRAM_BOT_TOKEN,
        configured_chat_id=TELEGRAM_CHAT_ID,
        report=report,
        metadata=metadata,
        ingest_batch_id=ingest_batch_id,
        analysis_run_id=analysis_run_id,
        tweet_count=tweet_count,
        format_analysis_for_telegram=_format_analysis_for_telegram,
        split_telegram_message=_split_telegram_message,
        telegram_api_request=_telegram_api_request,
    )


def _load_latest_success_analysis_run() -> Optional[Dict[str, Any]]:
    return load_latest_success_analysis_run(
        ANALYSIS_DB_PATH,
        ensure_schema=_ensure_analysis_db_schema,
        normalize_report=normalize_analysis_report,
    )


def analyze_ingest_batch(metadata: Dict[str, Any], rows: List[Dict[str, str]], ingest_batch_id: int) -> Dict[str, Any]:
    with _analysis_run_lock:
        return analyze_ingest_batch_flow(
            metadata,
            rows,
            ingest_batch_id,
            build_analysis_input=_build_analysis_input,
            analysis_user_prompt=_analysis_user_prompt,
            call_analysis_model=_call_analysis_model,
            save_analysis_run=_save_analysis_run,
            mark_tweets_analyzed=_mark_tweets_analyzed,
            push_analysis_to_telegram=_push_analysis_to_telegram,
            update_analysis_run_telegram_result=_update_analysis_run_telegram_result,
        )


def _run_pending_analysis_once(
    collection_run_id: Optional[str] = None,
    *,
    enforce_char_limit: bool = True,
) -> Dict[str, Any]:
    return run_pending_analysis_once_flow(
        load_pending_tweets_for_analysis=_load_pending_tweets_for_analysis,
        analyze_ingest_batch=analyze_ingest_batch,
        collection_run_id=collection_run_id,
        enforce_char_limit=enforce_char_limit,
    )


def _ensure_analysis_schedule_started() -> None:
    ensure_analysis_schedule_started(
        schedule_lock=_analysis_schedule_lock,
        schedule_stop=_analysis_schedule_stop,
        schedule_state=_analysis_schedule_state,
        poll_sec=ANALYSIS_POLL_SEC,
        thread_factory=threading.Thread,
        schedule_loop=_analysis_schedule_loop,
    )


def _dispatch_pending_analysis(
    trigger_source: str,
    trigger_reason: str,
    collection_run_id: Optional[str] = None,
    enforce_char_limit: bool = True,
) -> None:
    def _on_complete() -> None:
        _analysis_schedule_state.last_schedule_at_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with _analysis_schedule_lock:
            _analysis_schedule_state.dispatch_inflight = False
            _analysis_schedule_state.next_due_unix = time.time() + ANALYSIS_POLL_SEC

    dispatch_pending_analysis_flow(
        run_pending_analysis_once=_run_pending_analysis_once,
        normalize_collection_run_id=_normalize_collection_run_id,
        trigger_source=trigger_source,
        trigger_reason=trigger_reason,
        collection_run_id=collection_run_id,
        enforce_char_limit=enforce_char_limit,
        logger=lambda message: print(message, flush=True),
        on_complete=_on_complete,
    )


def _start_analysis_dispatch_thread(
    trigger_source: str,
    trigger_reason: str,
    collection_run_id: Optional[str],
    enforce_char_limit: bool,
) -> None:
    worker = threading.Thread(
        target=_dispatch_pending_analysis,
        args=(trigger_source, trigger_reason, collection_run_id, enforce_char_limit),
        daemon=True,
        name=f"x-agent-analysis-trigger-{trigger_source}",
    )
    worker.start()


def _maybe_trigger_analysis(
    trigger_source: str,
    collection_run_id: Optional[str] = None,
    *,
    enforce_char_limit: bool = True,
    allow_during_collection: bool = False,
) -> Dict[str, Any]:
    return maybe_trigger_analysis_flow(
        trigger_source=trigger_source,
        normalize_collection_run_id=_normalize_collection_run_id,
        get_pending_analysis_backlog=_get_pending_analysis_backlog,
        get_analysis_trigger_state=_get_analysis_trigger_state,
        is_collection_running=_run_sequence_lock.locked,
        analysis_schedule_lock=_analysis_schedule_lock,
        is_analysis_busy=lambda: _analysis_schedule_state.dispatch_inflight or _analysis_run_lock.locked(),
        mark_dispatch_inflight=lambda value: setattr(_analysis_schedule_state, "dispatch_inflight", value),
        start_dispatch_thread=_start_analysis_dispatch_thread,
        collection_run_id=collection_run_id,
        enforce_char_limit=enforce_char_limit,
        allow_during_collection=allow_during_collection,
    )


def _analysis_schedule_loop(poll_sec: int) -> None:
    run_analysis_schedule_loop(
        schedule_stop=_analysis_schedule_stop,
        schedule_lock=_analysis_schedule_lock,
        schedule_state=_analysis_schedule_state,
        poll_sec=poll_sec,
        maybe_trigger_analysis=_maybe_trigger_analysis,
        now_unix=time.time,
    )


def _get_analysis_page_status() -> Dict[str, Any]:
    _ensure_db_schema()
    _ensure_analysis_db_schema()

    backlog = _get_pending_analysis_backlog()

    latest_run = load_latest_analysis_run_summary(
        ANALYSIS_DB_PATH,
        ensure_schema=_ensure_analysis_db_schema,
    )

    trigger_state = _get_analysis_trigger_state(backlog)
    return build_analysis_page_status(
        schedule_lock=_analysis_schedule_lock,
        schedule_state=_analysis_schedule_state,
        analysis_run_lock=_analysis_run_lock,
        backlog=backlog,
        trigger_state=trigger_state,
        latest_run=latest_run,
        analysis_max_chars=ANALYSIS_MAX_CHARS,
        trigger_min_tweets=ANALYSIS_TRIGGER_MIN_TWEETS,
        trigger_min_chars=ANALYSIS_TRIGGER_MIN_CHARS,
        format_datetime_local=_format_datetime_local,
    )


def _build_settings_rows() -> List[Dict[str, str]]:
    current = _snapshot_runtime_settings()
    rows = []
    for key, meta in RUNTIME_SETTINGS_META.items():
        if key in SETTINGS_PAGE_HIDDEN_RUNTIME_KEYS:
            continue
        rows.append(
            {
                "key": key,
                "label": str(meta["label"]),
                "description": str(meta["description"]),
                "min": str(meta["min"]),
                "max": str(meta["max"]),
                "value": str(current[key]),
            }
        )
    return rows


def _build_integration_settings_rows() -> Dict[str, List[Dict[str, str]]]:
    current = _masked_integration_settings()
    grouped: Dict[str, List[Dict[str, str]]] = {"telegram": [], "server": []}
    for key, meta in INTEGRATION_SETTINGS_META.items():
        value_info = current.get(key, {})
        input_type = "password" if bool(meta.get("sensitive")) else "text"
        grouped.setdefault(str(meta.get("group") or "telegram"), []).append(
            {
                "key": key,
                "label": str(meta["label"]),
                "description": str(meta["description"]),
                "value": str(value_info.get("value") or ""),
                "configured": "1" if bool(value_info.get("configured")) else "0",
                "sensitive": "1" if bool(meta.get("sensitive")) else "0",
                "inputType": input_type,
            }
        )
    return grouped


def _settings_html() -> str:
    _ensure_settings_db_schema()
    integration_rows = _build_integration_settings_rows()
    return render_settings_html(
        nav_html=_site_nav_html("settings"),
        telegram_rows=integration_rows.get("telegram", []),
        server_rows=integration_rows.get("server", []),
    )


def _browse_analysis_html() -> str:
    if not ANALYSIS_DB_PATH.exists():
        missing_db_head = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>x-agent 分析结果</title>
<style>body{margin:0;color:#1d1d1f;background:linear-gradient(180deg,#fbfbfd 0%,#f5f5f7 100%);font-family:-apple-system,BlinkMacSystemFont,'SF Pro Text','Helvetica Neue',Arial,sans-serif}.topbar{position:sticky;top:0;background:rgba(245,245,247,.72);backdrop-filter:blur(18px);border-bottom:1px solid rgba(15,23,42,.06)}.site-nav{max-width:1180px;margin:0 auto;padding:14px 20px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}.site-nav-brand{font-size:.82rem;letter-spacing:.18em;text-transform:uppercase;color:#6e6e73;font-weight:700}.site-nav-links.site-nav-tabs{display:inline-flex;align-items:stretch;gap:3px;flex-wrap:wrap;padding:4px;border-radius:14px;background:rgba(255,255,255,.5);border:1px solid rgba(15,23,42,.08);box-shadow:inset 0 1px 0 rgba(255,255,255,.6)}.site-nav-tab{display:inline-flex;align-items:center;justify-content:center;padding:10px 16px;border-radius:11px;text-decoration:none;font-size:.93rem;font-weight:600;color:#6e6e73;border:1px solid transparent;cursor:pointer;transition:color .15s,background .15s,border-color .15s,box-shadow .15s}.site-nav-tab:hover{color:#1d1d1f;background:rgba(255,255,255,.78);border-color:rgba(15,23,42,.06)}.site-nav-tab-active{color:#1d1d1f;background:linear-gradient(180deg,#fff 0%,#f2f7ff 100%);border-color:rgba(0,113,227,.28);font-weight:700;box-shadow:0 4px 16px rgba(15,23,42,.08)}.page-shell{max-width:1180px;margin:0 auto;padding:16px 20px 36px}.panel{padding:22px 24px;border-radius:18px;border:1px solid rgba(15,23,42,.08);background:rgba(255,255,255,.78);box-shadow:0 24px 60px rgba(15,23,42,.08)}.analysis-llm-banner{margin-bottom:14px;border-color:rgba(217,119,6,.42)!important;background:rgba(255,251,235,.94)!important}.analysis-llm-banner p{margin:0;font-size:.95rem;line-height:1.55}.analysis-llm-banner a{color:#0969da;font-weight:600}</style>
</head><body>"""
        llm_banner = "" if _llm_integration_ready() else ANALYSIS_LLM_SETUP_BANNER_HTML
        return (
            missing_db_head
            + _site_nav_html("analysis")
            + '<main class="page-shell">'
            + llm_banner
            + '<section class="panel"><p>分析数据库尚不存在，请先完成一次抓取上传。</p></section></main></body></html>'
        )

    _ensure_analysis_db_schema()
    limit = _bound_int(request.args.get("limit"), 20, min_v=1, max_v=100)
    offset = _bound_int(request.args.get("offset"), 0, min_v=0, max_v=10_000_000)
    total = load_analysis_run_count(
        ANALYSIS_DB_PATH,
        ensure_schema=_ensure_analysis_db_schema,
    )
    rows = load_recent_analysis_runs(
        ANALYSIS_DB_PATH,
        ensure_schema=_ensure_analysis_db_schema,
        limit=limit,
        offset=offset,
    )
    pager = render_data_browser_pager_html(
        total=total,
        limit=limit,
        offset=offset,
        base_path="/analysis",
        page_sizes=(10, 20, 50),
        include_page_sizes=True,
    )
    status = _get_analysis_page_status()
    return render_analysis_html(
        analysis_db_path=str(ANALYSIS_DB_PATH),
        nav_html=_site_nav_html("analysis"),
        total=total,
        row_count=len(rows),
        limit=limit,
        offset=offset,
        nav_pager_html=pager,
        rows=rows,
        status=status,
        llm_ready=_llm_integration_ready(),
        telegram_push_ready=bool(TELEGRAM_BOT_TOKEN.strip()),
        normalize_analysis_report=normalize_analysis_report,
        render_object_list=render_object_list,
        render_string_list=render_string_list,
        render_notable_items=render_notable_items,
        format_datetime_local=_format_datetime_local,
    )


def open_new_chrome_home() -> None:
    open_new_chrome_home_runtime(
        target_home_url=TARGET_HOME_URL,
        run_process=subprocess.run,
    )


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "python"})


def _format_datetime_local(raw: Optional[str]) -> str:
    """将常见 ISO/UTC 时间串转为本地时区，显示为 YYYY-MM-DD HH:mm:ss。"""
    if not raw or not str(raw).strip():
        return "—"
    s = str(raw).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError, OSError):
        return s


def _format_tweet_datetime_local(raw: Optional[str]) -> str:
    return _format_datetime_local(raw)


def _browse_db_html() -> str:
    if not DB_PATH.exists():
        return render_data_missing_html(db_path=str(DB_PATH), nav_html=_site_nav_html("data"))

    limit = _bound_int(request.args.get("limit"), 100, min_v=1, max_v=500)
    offset = _bound_int(request.args.get("offset"), 0, min_v=0, max_v=10_000_000)
    browser_page = load_data_browser_page(DB_PATH, limit=limit, offset=offset, recent_batch_limit=15)
    total = int(browser_page["total"])
    rows = browser_page["rows"]
    nav = render_data_browser_pager_html(total=total, limit=limit, offset=offset)
    tweet_rows = render_data_browser_tweet_rows_html(
        rows,
        content_parser=lambda content_html: BeautifulSoup(
            f"<root>{content_html}</root>",
            "html.parser",
        ).find("root")
        or BeautifulSoup("<root></root>", "html.parser").find("root"),
        normalize_whitespace=normalize_whitespace,
        format_tweet_datetime_local=_format_tweet_datetime_local,
    )

    return render_data_browser_html(
        db_path=str(DB_PATH),
        nav_html=_site_nav_html("data"),
        total=total,
        row_count=len(rows),
        limit=limit,
        offset=offset,
        nav_pager_html=nav,
        tweet_rows_html=tweet_rows,
    )


@app.get("/")
def browse_db():
    """简单 HTML 页面：查看 x-agent.db 中的批次与推文。"""
    page = _browse_db_html()
    return Response(page, mimetype="text/html; charset=utf-8")


@app.post("/upload")
def upload():
    _ensure_analysis_schedule_started()
    body = request.get_json(silent=True) or {}
    metadata = body.get("metadata")
    html_chunks = body.get("htmlChunks")
    chunk_count = body.get("chunkCount")
    total_length = body.get("totalLength")

    if not metadata or not isinstance(metadata, dict) or not isinstance(html_chunks, list):
        return jsonify({"ok": False, "error": "缺少 metadata 或 htmlChunks"}), 400
    metadata = dict(metadata)
    collection_run_id = _normalize_collection_run_id(request.args.get("collectionRunId"))
    if collection_run_id:
        metadata["collectionRunId"] = collection_run_id
    if len(html_chunks) != chunk_count:
        return jsonify({"ok": False, "error": "chunkCount 与实际分块数量不一致"}), 400
    if len(html_chunks) > MAX_CHUNKS:
        return jsonify({"ok": False, "error": f"分块数量过多，最大允许 {MAX_CHUNKS}"}), 400

    primary_html = "".join(html_chunks)
    # 插件端 totalLength 来自 JS 的 String.length（UTF-16 码元）；Python len() 是 Unicode 码点数，
    # 含 emoji 等会不一致，不能只做 len 比较。
    if isinstance(total_length, int):
        if total_length > MAX_UPLOAD_HTML_UTF16:
            return jsonify(
                {
                    "ok": False,
                    "error": f"HTML 过大，最大允许 {MAX_UPLOAD_HTML_UTF16} 个 UTF-16 码元",
                    "detail": {"totalLength": total_length, "maxAllowed": MAX_UPLOAD_HTML_UTF16},
                }
            ), 400
        py_len = len(primary_html)
        js_len = utf16_code_unit_length(primary_html)
        if total_length not in (py_len, js_len):
            return jsonify(
                {
                    "ok": False,
                    "error": "HTML 长度校验失败，疑似分块传输不完整",
                    "detail": {"totalLength": total_length, "pyLen": py_len, "jsLen": js_len},
                }
            ), 400
        if js_len > MAX_UPLOAD_HTML_UTF16:
            return jsonify(
                {
                    "ok": False,
                    "error": f"HTML 过大，最大允许 {MAX_UPLOAD_HTML_UTF16} 个 UTF-16 码元",
                    "detail": {"totalLength": total_length, "jsLen": js_len, "maxAllowed": MAX_UPLOAD_HTML_UTF16},
                }
            ), 400

    cleaned_html = clean_primary_column_html(primary_html)
    rows = extract_tweet_rows_from_cleaned_html(cleaned_html)
    ingest = ingest_tweet_rows_to_sqlite(metadata, rows)

    return jsonify(
        {
            "ok": True,
            "dbPath": str(DB_PATH),
            "analysisDbPath": str(ANALYSIS_DB_PATH),
            "htmlLength": len(cleaned_html),
            "analysisStatus": "pending",
            "analysisSummary": "",
            "analysisError": "",
            "analysisScheduledInSec": _analysis_schedule_state.interval_sec,
            **ingest,
        }
    )


@app.post("/task-result")
def task_result():
    body = request.get_json(silent=True) or {}
    raw_id = body.get("taskId")
    task_id = _normalize_task_id(raw_id)
    if task_id is None:
        return jsonify({"ok": False, "error": "taskId 无效"}), 400

    save_task_result(
        task_id,
        {
            "ok": bool(body.get("ok", False)),
            "type": body.get("type", ""),
            "detail": body.get("detail", ""),
            "receivedAt": datetime.utcnow().isoformat() + "Z",
        },
    )
    return jsonify({"ok": True})


@app.post("/trigger-capture")
def trigger_capture():
    body = request.get_json(silent=True) or {}
    upload_endpoint = body.get("uploadEndpoint") or DEFAULT_UPLOAD_ENDPOINT
    task = create_task("capture", {"uploadEndpoint": upload_endpoint})
    return jsonify({"ok": True, "task": task})


@app.post("/trigger-close-tabs")
def trigger_close_tabs():
    body = request.get_json(silent=True) or {}
    mode = body.get("mode", "domain")
    domain = body.get("domain", "x.com")
    strict_url = body.get("strictUrl", "")
    task = create_task("close_tabs", {"closeRule": {"mode": mode, "domain": domain, "strictUrl": strict_url}})
    return jsonify({"ok": True, "task": task})


@app.get("/trigger-task")
def trigger_task():
    task = pop_pending_task()
    idle = {
        "shouldCapture": False,
        "shouldCloseTabs": False,
        "shouldScroll": False,
        "shouldSwitchSourceTab": False,
    }
    if not task:
        return jsonify(idle)

    if task["type"] == "close_tabs":
        return jsonify({**idle, "shouldCloseTabs": True, "id": task["id"], "closeRule": task["closeRule"]})

    if task["type"] == "capture":
        return jsonify({**idle, "shouldCapture": True, "id": task["id"], "uploadEndpoint": task["uploadEndpoint"]})

    if task["type"] == "scroll":
        return jsonify(
            {
                **idle,
                "shouldScroll": True,
                "id": task["id"],
                "scrollLines": int(task.get("scrollLines", 0)),
                "scrollTickPx": int(task.get("scrollTickPx", DEFAULT_SCROLL_TICK_PX)),
            }
        )

    if task["type"] == "switch_source_tab":
        return jsonify(
            {
                **idle,
                "shouldSwitchSourceTab": True,
                "id": task["id"],
                "selector": str(task.get("selector") or ""),
                "sourceIndex": int(task.get("sourceIndex", 0)),
                "expectListChange": bool(task.get("expectListChange", False)),
                "timeoutMs": int(task.get("timeoutMs", 12000)),
            }
        )

    return jsonify(idle)


def _merge_run_sequence_request_with_schedule_template(body: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    以持久化在调度状态中的 templateBody 为底，HTTP 请求 JSON 中的同名字段覆盖（显式传参优先）。
    未出现在请求中的键沿用 template；template 为空时行为与原先「仅请求体」一致。
    """
    base = dict(_run_sequence_schedule_state.template_body or {})
    incoming = dict(body or {})
    merged = {**base, **incoming}
    return {k: v for k, v in merged.items() if k not in _RUN_SEQUENCE_SCHEDULE_ONLY_KEYS}


def _merge_schedule_start_template_body(body: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    POST /schedule/run-sequence/start 专用：以当前已持久化的 templateBody 为底，请求 JSON 中的采集字段覆盖。
    避免仅提交 interval/空表单时把此前保存的 rounds 等参数整表替换掉。
    """
    incoming = dict(body or {})
    incoming_template = {k: v for k, v in incoming.items() if k not in _RUN_SEQUENCE_SCHEDULE_ONLY_KEYS}
    with _schedule_lock:
        base = dict(_run_sequence_schedule_state.template_body or {})
    merged = {**base, **incoming_template}
    return {k: v for k, v in merged.items() if k not in _RUN_SEQUENCE_SCHEDULE_ONLY_KEYS}


def _execute_run_sequence(body: Optional[Dict[str, Any]] = None) -> tuple[Dict[str, Any], int]:
    """
    执行与 POST /run-sequence 相同的流程（供 HTTP 与定时任务共用）。
    返回 (payload, http_status)。与手动触发互斥，避免与扩展抢同一 pending_task。
    """
    agent = _get_agent_ws_status()
    if not agent.get("connected"):
        return {
            "ok": False,
            "error": "Chrome 扩展 WebSocket 未连接，无法执行 run-sequence",
            "agent": agent,
        }, 409
    merged_body = _merge_run_sequence_request_with_schedule_template(body)
    config = build_run_sequence_config(
        merged_body,
        default_upload_endpoint=DEFAULT_UPLOAD_ENDPOINT,
        default_run_rounds=DEFAULT_RUN_ROUNDS,
        max_run_rounds=MAX_RUN_ROUNDS,
        default_scroll_lines=DEFAULT_SCROLL_LINES,
        max_scroll_lines=MAX_SCROLL_LINES,
        default_after_open_delay_sec=DEFAULT_AFTER_OPEN_DELAY_SEC,
        max_after_open_delay_sec=MAX_AFTER_OPEN_DELAY_SEC,
        default_close_task_timeout_sec=DEFAULT_CLOSE_TASK_TIMEOUT_SEC,
        default_capture_task_timeout_sec=DEFAULT_CAPTURE_TASK_TIMEOUT_SEC,
        max_task_timeout_sec=MAX_TASK_TIMEOUT_SEC,
        default_scroll_tick_px=DEFAULT_SCROLL_TICK_PX,
        bound_int=_bound_int,
        append_query_params=_append_query_params,
        now_ms=lambda: int(time.time() * 1000),
    )
    with _run_sequence_lock:
        payload, status = execute_run_sequence(
            config,
            create_task=create_task,
            wait_task_done=lambda task_id, timeout_seconds: wait_task_done(task_id, timeout_seconds),
            open_new_chrome_home=open_new_chrome_home,
            sleep=time.sleep,
            maybe_trigger_analysis=_maybe_trigger_analysis,
            set_last_run_at_iso=lambda value: (
                setattr(_run_sequence_schedule_state, "last_run_at_iso", value),
                _persist_run_sequence_schedule_state(),
            )[-1],
            now_iso=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    # Collection lock has been released here: analysis can now start safely.
    if status == 200 and payload.get("ok"):
        config_payload = payload.get("config") if isinstance(payload.get("config"), dict) else {}
        collection_run_id = str(config_payload.get("collectionRunId") or "")
        payload["analysisTrigger"] = _maybe_trigger_analysis(
            "run-sequence-complete",
            collection_run_id,
            enforce_char_limit=False,
            allow_during_collection=False,
        )

    return payload, status


def _schedule_run_sequence_loop(interval_sec: int, immediate_first: bool) -> None:
    run_run_sequence_schedule_loop(
        schedule_stop=_schedule_stop,
        schedule_lock=_schedule_lock,
        schedule_state=_run_sequence_schedule_state,
        interval_sec=interval_sec,
        immediate_first=immediate_first,
        execute_run_sequence=_execute_run_sequence,
        resolve_next_due=resolve_schedule_next_due,
        sleep=time.sleep,
        now_unix=time.time,
        log_info=lambda message: print(message, flush=True),
        now_local_text=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        persist_state=_persist_run_sequence_schedule_state,
    )


@app.post("/run-sequence")
def run_sequence():
    """
    可选 JSON 字段（均有默认值）：
      uploadEndpoint, rounds, scrollLines, lineDelta, tickSleepSec,
      afterOpenDelaySec, closeTaskTimeoutSec, captureTaskTimeoutSec,
      scrollMode（server=本机 Quartz 滚轮 | plugin=Chrome 插件 DOM 滚动）,
      scrollTickPx（仅插件模式：每「行」像素，默认 72）

    请求 JSON 可与定时任务 templateBody 合并：未传的字段沿用已持久化的调度参数，传了的字段覆盖。
    """
    body = request.get_json(silent=True) or {}
    payload, status = _execute_run_sequence(body)
    return jsonify(payload), status


@app.post("/run-sequence/now")
def run_sequence_now():
    """
    立即执行一轮 run-sequence；请求体与 POST /run-sequence 相同。
    空对象或未传的键会静默合并当前定时任务的 templateBody（与调度页「当前」一致），显式传入的键仍优先覆盖。
    成功且当前有定时任务在跑时，将下次自动执行推迟到「此刻 + 间隔」。
    """
    body = request.get_json(silent=True) or {}
    payload, status = _execute_run_sequence(body)
    if status == 200 and payload.get("ok"):
        _bump_schedule_next_due_if_running()
    out = dict(payload)
    out["lastRunSequenceAt"] = _run_sequence_schedule_state.last_run_at_iso
    with _schedule_lock:
        out["nextScheduledRunAt"] = (
            _utc_iso_z_from_timestamp(_run_sequence_schedule_state.next_due_unix)
            if (
                _run_sequence_schedule_state.thread is not None
                and _run_sequence_schedule_state.thread.is_alive()
                and _run_sequence_schedule_state.next_due_unix > 0
            )
            else None
        )
    return jsonify(out), status


@app.post("/schedule/run-sequence/start")
def schedule_run_sequence_start():
    """
    启动后台定时任务：每隔 intervalSec（默认 900，即 15 分钟）执行一次与 POST /run-sequence 相同的逻辑。
    请求体可选字段与 /run-sequence 相同，另可传：
      intervalSec / interval_sec（60～86400）、
      immediateFirstRun / immediate_first_run（首轮是否不等待立即执行）。
    """
    blocked = _require_agent_connected()
    if blocked is not None:
        return blocked

    body = request.get_json(silent=True) or {}
    interval_sec = _bound_int(
        body.get("intervalSec", body.get("interval_sec")),
        SCHEDULE_INTERVAL_SEC_DEFAULT,
        min_v=60,
        max_v=86400,
    )
    immediate_first = _coerce_bool(
        body.get("immediateFirstRun", body.get("immediate_first_run")),
        default=False,
    )
    template_body = _merge_schedule_start_template_body(body)

    return jsonify(
        start_run_sequence_schedule(
            schedule_lock=_schedule_lock,
            schedule_stop=_schedule_stop,
            schedule_state=_run_sequence_schedule_state,
            interval_sec=interval_sec,
            immediate_first=immediate_first,
            template_body=template_body,
            thread_factory=threading.Thread,
            schedule_loop=_schedule_run_sequence_loop,
            resolve_start_due=resolve_schedule_start_due,
            utc_iso_from_timestamp=_utc_iso_z_from_timestamp,
            persist_state=_persist_run_sequence_schedule_state,
        )
    )


@app.patch("/schedule/run-sequence/params")
def schedule_run_sequence_update_params():
    """
    更新定时任务参数并写入设置库（与是否正在运行无关）。
    - 运行中：更新 templateBody / 间隔，不重启线程；interval 仅改元数据，不重置当前 next_due_unix。
    - 未运行：同样持久化，供下次启动与手动 /run-sequence 合并；可写 immediateFirstRun（下次启动生效）。
    运行中时 immediateFirstRun 仍忽略。
    """
    body = request.get_json(silent=True) or {}
    skip_keys = {"immediateFirstRun", "immediate_first_run"}

    with _schedule_lock:
        if not _run_sequence_schedule_state.enabled:
            raw_imm = body.get("immediateFirstRun", body.get("immediate_first_run"))
            if raw_imm is not None:
                _run_sequence_schedule_state.last_immediate = _coerce_bool(
                    raw_imm,
                    default=bool(_run_sequence_schedule_state.last_immediate),
                )
        raw_interval = body.get("intervalSec", body.get("interval_sec"))
        if raw_interval is not None:
            _run_sequence_schedule_state.interval_sec = _bound_int(
                raw_interval,
                _run_sequence_schedule_state.interval_sec,
                min_v=60,
                max_v=86400,
            )
        new_params = {k: v for k, v in body.items() if k not in skip_keys and k not in ("intervalSec", "interval_sec")}
        _run_sequence_schedule_state.template_body.update(new_params)

    _persist_run_sequence_schedule_state()
    return jsonify(
        build_run_sequence_schedule_status(
            schedule_lock=_schedule_lock,
            schedule_state=_run_sequence_schedule_state,
            default_interval_sec=SCHEDULE_INTERVAL_SEC_DEFAULT,
            get_agent_status=_get_agent_ws_status,
            utc_iso_from_timestamp=_utc_iso_z_from_timestamp,
        )
    )


@app.post("/schedule/run-sequence/stop")
def schedule_run_sequence_stop():
    """停止定时任务（当前正在执行的一轮会跑完后再退出等待循环）。"""
    return jsonify(
        stop_run_sequence_schedule(
            schedule_lock=_schedule_lock,
            schedule_stop=_schedule_stop,
            schedule_state=_run_sequence_schedule_state,
            persist_state=_persist_run_sequence_schedule_state,
        )
    )


@app.get("/schedule/run-sequence/status")
def schedule_run_sequence_status():
    payload = build_run_sequence_schedule_status(
        schedule_lock=_schedule_lock,
        schedule_state=_run_sequence_schedule_state,
        default_interval_sec=SCHEDULE_INTERVAL_SEC_DEFAULT,
        get_agent_status=_get_agent_ws_status,
        utc_iso_from_timestamp=_utc_iso_z_from_timestamp,
    )
    # Treat lock-held state as collecting to avoid UI showing countdown while a run is in progress.
    payload["isCollecting"] = bool(payload.get("isCollecting")) or _run_sequence_lock.locked()
    return jsonify(payload)


def _schedule_ui_html() -> str:
    return render_schedule_ui_html(
        nav_html=_site_nav_html("schedule"),
        default_minutes=max(1, SCHEDULE_INTERVAL_SEC_DEFAULT // 60),
        default_run_rounds=DEFAULT_RUN_ROUNDS,
        default_scroll_lines=DEFAULT_SCROLL_LINES,
        default_scroll_tick_px=DEFAULT_SCROLL_TICK_PX,
        runtime_rows=_build_settings_rows(),
    )


@app.get("/schedule")
def schedule_ui():
    """定时任务配置与启停页面。"""
    return Response(_schedule_ui_html(), mimetype="text/html; charset=utf-8")


@app.get("/settings")
def settings_ui():
    return Response(_settings_html(), mimetype="text/html; charset=utf-8")


@app.get("/settings/runtime")
def runtime_settings_status():
    _ensure_settings_db_schema()
    return jsonify({"ok": True, "settings": _snapshot_runtime_settings()})


@app.post("/settings/runtime")
def runtime_settings_update():
    body = request.get_json(silent=True) or {}
    allowed = {key: body[key] for key in RUNTIME_SETTINGS_META if key in body}
    if not allowed:
        return jsonify({"ok": False, "error": "缺少可更新的运行设置字段"}), 400

    _ensure_settings_db_schema()
    apply_result = _apply_runtime_settings(allowed)
    save_settings(
        SETTINGS_DB_PATH,
        apply_result["current"],
        updated_at=datetime.utcnow().isoformat() + "Z",
    )
    return jsonify({"ok": True, **apply_result})


@app.get("/settings/integrations")
def integrations_settings_status():
    _ensure_settings_db_schema()
    with _integration_settings_lock:
        catalog_items = [catalog_entry_public(e) for e in _openai_provider_catalog]
    return jsonify(
        {
            "ok": True,
            "settings": _masked_integration_settings(),
            "openaiCatalog": {"items": catalog_items},
            "openaiActive": {
                "providerId": _resolve_active_catalog_provider_id(),
                "baseURL": str(OPENAI_BASEURL or ""),
                "model": str(OPENAI_MODEL or ""),
                "configured": bool(str(OPENAI_BASEURL or "").strip() and str(OPENAI_KEY or "").strip()),
            },
        }
    )


@app.post("/settings/integrations")
def integrations_settings_update():
    body = request.get_json(silent=True) or {}
    allowed = {key: body[key] for key in INTEGRATION_SETTINGS_META if key in body}
    if not allowed:
        return jsonify({"ok": False, "error": "缺少可更新的集成设置字段"}), 400

    _ensure_settings_db_schema()
    apply_result = _apply_integration_settings(allowed)
    save_settings(
        SETTINGS_DB_PATH,
        _snapshot_integration_settings(),
        updated_at=datetime.utcnow().isoformat() + "Z",
    )
    return jsonify({"ok": True, **apply_result})


@app.get("/settings/integrations/openai/catalog-models")
def openai_catalog_models_list():
    _ensure_settings_db_schema()
    with _integration_settings_lock:
        items = [catalog_entry_public(e) for e in _openai_provider_catalog]
    return jsonify({"ok": True, "items": items})


@app.post("/settings/integrations/openai/fetch-models")
def openai_catalog_fetch_models():
    body = request.get_json(silent=True) or {}
    base_raw = str(body.get("baseurl") or body.get("baseURL") or "").strip()
    key_raw = str(body.get("key") or body.get("apiKey") or "").strip()
    if not base_raw or not key_raw:
        return jsonify({"ok": False, "error": "baseURL 与 API Key 不能为空"}), 400
    try:
        models = fetch_openai_compatible_model_ids(
            baseurl=base_raw,
            api_key=key_raw,
            timeout_sec=ANALYSIS_TIMEOUT_SEC,
        )
    except (RuntimeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "models": models})


@app.post("/settings/integrations/openai/catalog")
def openai_catalog_add():
    body = request.get_json(silent=True) or {}
    base_raw = str(body.get("baseurl") or body.get("baseURL") or "").strip()
    key_raw = str(body.get("key") or body.get("apiKey") or "").strip()
    if not base_raw or not key_raw:
        return jsonify({"ok": False, "error": "baseURL 与 API Key 不能为空"}), 400
    nb = normalize_llm_baseurl(base_raw)
    nk = normalize_catalog_key(key_raw)
    with _integration_settings_lock:
        for e in _openai_provider_catalog:
            if normalize_llm_baseurl(str(e.get("baseurl") or "")) == nb and normalize_catalog_key(str(e.get("key") or "")) == nk:
                return jsonify({"ok": False, "error": "已存在相同的 baseURL 与 API Key 组合"}), 409
    try:
        models = fetch_openai_compatible_model_ids(
            baseurl=base_raw,
            api_key=key_raw,
            timeout_sec=ANALYSIS_TIMEOUT_SEC,
        )
    except (RuntimeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    entry = {
        "id": str(uuid.uuid4()),
        "baseurl": nb,
        "key": nk,
        "models": models,
        "modelsFetchedAt": _now_utc_iso(),
    }
    with _integration_settings_lock:
        was_empty = len(_openai_provider_catalog) == 0
        for e in _openai_provider_catalog:
            if normalize_llm_baseurl(str(e.get("baseurl") or "")) == nb and normalize_catalog_key(str(e.get("key") or "")) == nk:
                return jsonify({"ok": False, "error": "已存在相同的 baseURL 与 API Key 组合"}), 409
        _openai_provider_catalog.append(entry)
    _persist_openai_provider_catalog_to_store()
    if was_empty and models:
        _apply_integration_settings(
            {
                "openai_baseurl": nb,
                "openai_key": nk,
                "openai_model": str(models[0]),
            }
        )
        save_settings(
            SETTINGS_DB_PATH,
            _snapshot_integration_settings(),
            updated_at=_now_utc_iso(),
        )
    return jsonify({"ok": True, "entry": catalog_entry_public(entry)})


@app.post("/settings/integrations/openai/active")
def openai_catalog_set_active():
    body = request.get_json(silent=True) or {}
    pid = str(body.get("providerId") or "").strip()
    model = str(body.get("model") or "").strip()
    if not pid or not model:
        return jsonify({"ok": False, "error": "providerId 与 model 不能为空"}), 400
    with _integration_settings_lock:
        ent = next((e for e in _openai_provider_catalog if str(e.get("id") or "") == pid), None)
    if not ent:
        return jsonify({"ok": False, "error": "未找到该网关配置"}), 404
    mlist = ent.get("models") if isinstance(ent.get("models"), list) else []
    if mlist and model not in [str(x) for x in mlist]:
        return jsonify({"ok": False, "error": "所选模型不在该网关的模型列表中，请先刷新模型列表。"}), 400
    _apply_integration_settings(
        {
            "openai_baseurl": str(ent.get("baseurl") or ""),
            "openai_key": str(ent.get("key") or ""),
            "openai_model": model,
        }
    )
    save_settings(
        SETTINGS_DB_PATH,
        _snapshot_integration_settings(),
        updated_at=_now_utc_iso(),
    )
    return jsonify(
        {
            "ok": True,
            "openaiActive": {
                "providerId": _resolve_active_catalog_provider_id(),
                "baseURL": str(OPENAI_BASEURL or ""),
                "model": str(OPENAI_MODEL or ""),
            },
        }
    )


@app.post("/settings/integrations/openai/test-model")
def openai_catalog_test_model():
    body = request.get_json(silent=True) or {}
    pid = str(body.get("providerId") or "").strip()
    model = str(body.get("model") or "").strip()
    if not pid or not model:
        return jsonify({"ok": False, "error": "providerId 与 model 不能为空"}), 400
    with _integration_settings_lock:
        ent = next((e for e in _openai_provider_catalog if str(e.get("id") or "") == pid), None)
    if not ent:
        return jsonify({"ok": False, "error": "未找到该网关配置"}), 404
    mlist = ent.get("models") if isinstance(ent.get("models"), list) else []
    if mlist and model not in [str(x) for x in mlist]:
        return jsonify({"ok": False, "error": "所选模型不在该网关的模型列表中，请先刷新模型列表。"}), 400
    base = str(ent.get("baseurl") or "").strip()
    key = str(ent.get("key") or "").strip()
    if not base or not key:
        return jsonify({"ok": False, "error": "网关缺少 baseURL 或 Key"}), 500
    try:
        snippet = ping_openai_compatible_chat_client(
            openai_baseurl=base,
            openai_key=key,
            openai_model=model,
            timeout_sec=ANALYSIS_TIMEOUT_SEC,
        )
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "snippet": snippet[:240]})


@app.post("/settings/integrations/openai/catalog/<eid>/refresh-models")
def openai_catalog_refresh_models(eid: str):
    eid = str(eid or "").strip()
    if not eid:
        return jsonify({"ok": False, "error": "缺少 id"}), 400
    with _integration_settings_lock:
        ent = next((e for e in _openai_provider_catalog if str(e.get("id") or "") == eid), None)
    if not ent:
        return jsonify({"ok": False, "error": "未找到该网关配置"}), 404
    try:
        models = fetch_openai_compatible_model_ids(
            baseurl=str(ent.get("baseurl") or ""),
            api_key=str(ent.get("key") or ""),
            timeout_sec=ANALYSIS_TIMEOUT_SEC,
        )
    except (RuntimeError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    ent = dict(ent)
    ent["models"] = models
    ent["modelsFetchedAt"] = _now_utc_iso()
    active_before = _resolve_active_catalog_provider_id()
    openai_active: Optional[Dict[str, str]] = None
    with _integration_settings_lock:
        for i, e in enumerate(_openai_provider_catalog):
            if str(e.get("id") or "") == eid:
                _openai_provider_catalog[i] = ent
                break
    _persist_openai_provider_catalog_to_store()
    if active_before == eid:
        current_model = str(OPENAI_MODEL or "")
        clean_models = [str(m) for m in models if str(m).strip()]
        if clean_models and current_model not in clean_models:
            _apply_integration_settings(
                {
                    "openai_baseurl": str(ent.get("baseurl") or ""),
                    "openai_key": str(ent.get("key") or ""),
                    "openai_model": clean_models[0],
                }
            )
            save_settings(
                SETTINGS_DB_PATH,
                _snapshot_integration_settings(),
                updated_at=_now_utc_iso(),
            )
        openai_active = {
            "providerId": _resolve_active_catalog_provider_id(),
            "baseURL": str(OPENAI_BASEURL or ""),
            "model": str(OPENAI_MODEL or ""),
        }
    payload = {"ok": True, "entry": catalog_entry_public(ent)}
    if openai_active is not None:
        payload["openaiActive"] = openai_active
    return jsonify(payload)


@app.delete("/settings/integrations/openai/catalog/<eid>")
def openai_catalog_delete(eid: str):
    eid = str(eid or "").strip()
    if not eid:
        return jsonify({"ok": False, "error": "缺少 id"}), 400
    active_before = _resolve_active_catalog_provider_id()
    with _integration_settings_lock:
        new_list = [e for e in _openai_provider_catalog if str(e.get("id") or "") != eid]
        if len(new_list) == len(_openai_provider_catalog):
            return jsonify({"ok": False, "error": "未找到该网关配置"}), 404
        _openai_provider_catalog.clear()
        _openai_provider_catalog.extend(new_list)
    _persist_openai_provider_catalog_to_store()
    if active_before == eid:
        _reconcile_active_llm_after_catalog_change()
    return jsonify({"ok": True})


@app.get("/settings/analysis-prompt")
def analysis_prompt_settings_get():
    _ensure_settings_db_schema()
    return jsonify(
        {
            "ok": True,
            "pack": _snapshot_analysis_prompt_pack(),
            "factoryDefaults": factory_prompt_pack(),
            "hints": schema_hints(),
        }
    )


@app.post("/settings/analysis-prompt")
def analysis_prompt_settings_update():
    body = request.get_json(silent=True) or {}
    pack = body.get("pack")
    if not isinstance(pack, dict):
        return jsonify({"ok": False, "error": "请求体需包含 pack 对象"}), 400
    ok, errors, warnings = _try_apply_analysis_prompt_pack(pack)
    if not ok:
        return jsonify({"ok": False, "errors": errors, "warnings": warnings}), 400
    _ensure_settings_db_schema()
    save_settings(
        SETTINGS_DB_PATH,
        {ANALYSIS_PROMPT_PACK_SETTINGS_KEY: _snapshot_analysis_prompt_pack()},
        updated_at=datetime.utcnow().isoformat() + "Z",
    )
    return jsonify({"ok": True, "warnings": warnings, "pack": _snapshot_analysis_prompt_pack()})


@app.post("/settings/analysis-prompt/preview")
def analysis_prompt_settings_preview():
    body = request.get_json(silent=True) or {}
    base = _snapshot_analysis_prompt_pack()
    overrides = {
        k: body[k]
        for k in ("systemPrompt", "userTemplate", "localizeSystemPrompt", "strictOutputKeys")
        if k in body
    }
    raw_pid = body.get("profileId")
    profile_id = str(raw_pid).strip() if raw_pid not in (None, "") else None
    merged = merge_preview_profile(base, overrides, profile_id)
    errs, warns = validate_prompt_pack(merged)
    if errs:
        return jsonify({"ok": False, "errors": errs, "warnings": warns}), 400
    prof: Optional[Dict[str, Any]] = None
    if profile_id:
        for p in merged.get("profiles") or []:
            if isinstance(p, dict) and str(p.get("id") or "") == profile_id:
                prof = p
                break
    if prof is None:
        prof = resolve_profile_for_metadata(
            merged,
            {"collectionRunId": str(body.get("sampleCollectionRunId") or "")},
        )
    sample_source = str(body.get("sampleSource") or "latest").strip().lower()
    if sample_source == "demo":
        sample: Dict[str, Any] = dict(SAMPLE_INPUT_PAYLOAD)
        used = "demo"
    else:
        loaded = load_latest_success_input_json(
            ANALYSIS_DB_PATH,
            ensure_schema=_ensure_analysis_db_schema,
        )
        if isinstance(loaded, dict) and loaded:
            sample = loaded
            used = "latest"
        else:
            sample = dict(SAMPLE_INPUT_PAYLOAD)
            used = "demo"
    try:
        rendered = render_user_prompt(str(prof.get("userTemplate") or ""), sample)
    except ValueError as exc:
        return jsonify({"ok": False, "errors": [str(exc)], "warnings": warns}), 400
    system = str(prof.get("systemPrompt") or "").strip() or build_analysis_system_prompt()
    return jsonify(
        {
            "ok": True,
            "warnings": warns,
            "systemPrompt": system,
            "renderedUserPrompt": rendered,
            "systemPromptChars": len(system),
            "renderedUserPromptChars": len(rendered),
            "sampleUsed": used,
        }
    )


@app.get("/analysis")
def browse_analysis():
    """查看大模型分析结果。"""
    _ensure_analysis_schedule_started()
    page = _browse_analysis_html()
    return Response(page, mimetype="text/html; charset=utf-8")


@app.get("/analysis/status")
def analysis_status():
    _ensure_analysis_schedule_started()
    return jsonify({"ok": True, **_get_analysis_page_status()})


@app.get("/api/version")
def api_version():
    """轻量版本戳：返回两个 DB 文件的最后修改时间（unix 秒），用于前端轮询感知数据变化。"""
    def _mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime if p.exists() else 0.0
        except OSError:
            return 0.0
    return jsonify({
        "ingest": _mtime(DB_PATH),
        "analysis": _mtime(ANALYSIS_DB_PATH),
    })


@app.post("/analysis/run-latest")
def run_latest_analysis():
    """与定时调度相同：从全局未分析队列按字/条数预算选取一批，而非仅「最新 ingest 批次」。"""
    _ensure_analysis_schedule_started()
    result = _run_pending_analysis_once()
    status = str(result.get("analysisStatus") or "")
    if status == "idle":
        return jsonify(
            {
                "ok": False,
                "error": str(result.get("message") or "暂无未分析推文"),
                **{k: v for k, v in result.items() if k not in ("ok", "message")},
            }
        ), 404
    status_code = 200 if result.get("ok") else 502
    return jsonify({"ok": bool(result.get("ok")), **result}), status_code


@app.post("/analysis/push-latest-telegram")
def push_latest_analysis_to_telegram():
    latest = _load_latest_success_analysis_run()
    if latest is None:
        return jsonify({"ok": False, "error": "暂无可推送的成功分析报告。"}), 404

    result = _push_analysis_to_telegram(
        report=latest.get("report") or {},
        metadata=latest.get("metadata") or {},
        ingest_batch_id=int(latest.get("ingest_batch_id") or 0),
        analysis_run_id=int(latest.get("analysis_run_id") or 0),
        tweet_count=int(latest.get("tweet_count") or 0),
    )
    _update_analysis_run_telegram_result(
        int(latest.get("analysis_run_id") or 0),
        str(result.get("telegramStatus") or ""),
        str(result.get("telegramError") or ""),
    )
    if result.get("telegramStatus") != "sent":
        return jsonify(
            {
                "ok": False,
                "analysisRunId": int(latest.get("analysis_run_id") or 0),
                "error": result.get("telegramError") or "Telegram 推送失败",
                **result,
            }
        ), 502

    return jsonify(
        {
            "ok": True,
            "analysisRunId": int(latest.get("analysis_run_id") or 0),
            **result,
        }
    )


@app.get("/analysis/publish/airdrop-saved")
def analysis_publish_airdrop_saved():
    """读取服务端为某次分析 run 保存的热度筛选与推文草稿（独立 SQLite，与端口/浏览器无关）。"""
    _ensure_airdrop_publish_db_schema()
    run_id = int(request.args.get("analysisRunId") or request.args.get("analysis_run_id") or 0)
    if run_id <= 0:
        return jsonify({"ok": False, "error": "缺少有效的 analysis_run_id"}), 400
    st = load_airdrop_publish_state_repo(AIRDROP_PUBLISH_DB_PATH, analysis_run_id=run_id)
    if st is None:
        return jsonify(
            {
                "ok": True,
                "analysisRunId": run_id,
                "rank": None,
                "draft": None,
                "updated_at": None,
                "postedToXAt": None,
            }
        )
    rank = st.get("rank") or {}
    draft = st.get("draft") or {}
    posted_raw = str(st.get("posted_to_x_at") or "").strip()
    posted_to_x = posted_raw or None
    if not rank.get("selected_items"):
        rank = None
    if not (str(draft.get("full_text") or "").strip() or draft.get("main_tweet") or draft.get("thread") or draft.get("hashtags_line")):
        draft = None
    return jsonify(
        {
            "ok": True,
            "analysisRunId": run_id,
            "rank": rank,
            "draft": draft,
            "updated_at": st.get("updated_at"),
            "postedToXAt": posted_to_x,
        }
    )


@app.post("/analysis/publish/airdrop-save-draft")
def analysis_publish_airdrop_save_draft():
    """仅保存用户编辑后的推文正文（不写 LLM），与 analysisRunId 绑定。"""
    body = request.get_json(silent=True) or {}
    run_id = int(body.get("analysisRunId") or body.get("analysis_run_id") or 0)
    if run_id <= 0:
        return jsonify({"ok": False, "error": "缺少有效的 analysisRunId"}), 400
    draft_raw = body.get("draft")
    if not isinstance(draft_raw, dict):
        return jsonify({"ok": False, "error": "请求体需包含 draft 对象"}), 400
    _ensure_airdrop_publish_db_schema()
    draft_st = _airdrop_draft_payload_for_store(draft_raw)
    upsert_airdrop_publish_state_repo(
        AIRDROP_PUBLISH_DB_PATH,
        analysis_run_id=run_id,
        draft=draft_st,
        clear_draft=False,
        updated_at=_airdrop_publish_now_iso(),
    )
    return jsonify({"ok": True, "analysisRunId": run_id, "draft": draft_st})


@app.post("/analysis/publish/airdrop-mark-posted")
def analysis_publish_airdrop_mark_posted():
    """记录用户已点击「Post to X」（打开 intent 发帖页），用于展示「已发布」印章。"""
    body = request.get_json(silent=True) or {}
    run_id = int(body.get("analysisRunId") or body.get("analysis_run_id") or 0)
    if run_id <= 0:
        return jsonify({"ok": False, "error": "缺少有效的 analysisRunId"}), 400
    now = _airdrop_publish_now_iso()
    _ensure_airdrop_publish_db_schema()
    upsert_airdrop_publish_state_repo(
        AIRDROP_PUBLISH_DB_PATH,
        analysis_run_id=run_id,
        posted_to_x_at=now,
        updated_at=now,
    )
    box = load_airdrop_publish_state_repo(AIRDROP_PUBLISH_DB_PATH, analysis_run_id=run_id)
    posted = str((box or {}).get("posted_to_x_at") or now).strip()
    return jsonify({"ok": True, "analysisRunId": run_id, "postedToXAt": posted})


@app.get("/analysis/publish/airdrop-posted-map")
def analysis_publish_airdrop_posted_map():
    """批量查询若干次分析是否已记录 Post to X，供列表页印章一次性渲染。"""
    raw = request.args.get("run_ids") or request.args.get("run_ids[]") or ""
    parts = [p.strip() for p in raw.replace(",", " ").split() if p.strip().isdigit()]
    ids = [int(p) for p in parts[:120]]
    if not ids:
        return jsonify({"ok": True, "postedMap": {}})
    _ensure_airdrop_publish_db_schema()
    m = list_airdrop_posted_to_x_at_repo(AIRDROP_PUBLISH_DB_PATH, analysis_run_ids=ids)
    return jsonify({"ok": True, "postedMap": {str(k): v for k, v in m.items()}})


@app.post("/analysis/publish/airdrop-rank")
def analysis_publish_airdrop_rank():
    """阶段 A：全量 airdrop_watchlist 送 LLM 做热度排序与建议条数（1～3）。"""
    if not _llm_integration_ready():
        return jsonify({"ok": False, "error": "请先在设置中配置 LLM（Base URL + API Key）。"}), 400
    body = request.get_json(silent=True) or {}
    run_id = int(body.get("analysisRunId") or body.get("analysis_run_id") or 0)
    if run_id <= 0:
        return jsonify({"ok": False, "error": "缺少有效的 analysisRunId"}), 400
    row = load_analysis_run_by_id_repo(
        ANALYSIS_DB_PATH,
        run_id=run_id,
        ensure_schema=_ensure_analysis_db_schema,
    )
    if row is None:
        return jsonify({"ok": False, "error": "分析记录不存在。"}), 404
    if str(row["status"] or "").strip() != "success":
        return jsonify({"ok": False, "error": "仅支持分析状态为 success 的记录。"}), 400
    watch, summary = _parse_airdrop_watchlist_from_analysis_row(row)
    if not watch:
        return jsonify({"ok": False, "error": "该次分析没有空投观察条目。"}), 404
    cleaned = sanitize_airdrop_watchlist(watch)
    if not cleaned:
        return jsonify({"ok": False, "error": "空投观察条目为空或无法解析。"}), 404
    user_msg = build_airdrop_rank_user_message(airdrop_watchlist=cleaned, executive_summary=summary)
    try:
        parsed, _raw = _call_publish_json_llm(AIRDROP_RANK_SYSTEM, user_msg, temperature=0.28)
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    applied = apply_airdrop_rank_response(parsed, original_watchlist=cleaned)
    clear_draft = bool(body.get("clearDraft") or body.get("clear_draft"))
    _ensure_airdrop_publish_db_schema()
    upsert_airdrop_publish_state_repo(
        AIRDROP_PUBLISH_DB_PATH,
        analysis_run_id=run_id,
        rank=_airdrop_rank_payload_for_store(applied),
        clear_draft=clear_draft,
        updated_at=_airdrop_publish_now_iso(),
    )
    box = load_airdrop_publish_state_repo(AIRDROP_PUBLISH_DB_PATH, analysis_run_id=run_id)
    saved_draft = (box or {}).get("draft") or {}
    return jsonify({"ok": True, "analysisRunId": run_id, **applied, "savedDraft": saved_draft})


@app.post("/analysis/publish/airdrop-draft")
def analysis_publish_airdrop_draft():
    """阶段 B：将阶段 A 选中的条目生成适合发 X 的中文文案（JSON）。"""
    if not _llm_integration_ready():
        return jsonify({"ok": False, "error": "请先在设置中配置 LLM（Base URL + API Key）。"}), 400
    body = request.get_json(silent=True) or {}
    run_id = int(body.get("analysisRunId") or body.get("analysis_run_id") or 0)
    if run_id <= 0:
        return jsonify({"ok": False, "error": "缺少有效的 analysisRunId，无法保存推文草稿。"}), 400
    selected = body.get("selectedItems") if isinstance(body.get("selectedItems"), list) else body.get("selected_items")
    if not isinstance(selected, list) or not selected:
        return jsonify({"ok": False, "error": "请求体需包含非空数组 selectedItems。"}), 400
    cleaned = sanitize_airdrop_watchlist([x for x in selected if isinstance(x, dict)])
    if not cleaned:
        return jsonify({"ok": False, "error": "selectedItems 中没有有效对象。"}), 400
    if len(cleaned) > 3:
        cleaned = cleaned[:3]
    user_msg = build_airdrop_draft_user_message(selected_items=cleaned)
    try:
        parsed, _raw = _call_publish_json_llm(build_airdrop_draft_system_prompt(), user_msg, temperature=0.52)
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    draft = apply_airdrop_draft_response(parsed)
    if not draft.get("main_tweet"):
        return jsonify({"ok": False, "error": "模型未返回 main_tweet，请重试或换模型。"}), 502
    draft_st = _airdrop_draft_payload_for_store(draft)
    _ensure_airdrop_publish_db_schema()
    upsert_airdrop_publish_state_repo(
        AIRDROP_PUBLISH_DB_PATH,
        analysis_run_id=run_id,
        draft=draft_st,
        clear_draft=False,
        updated_at=_airdrop_publish_now_iso(),
    )
    return jsonify({"ok": True, "analysisRunId": run_id, **draft})


@app.post("/analysis/publish/humanize")
def analysis_publish_humanize():
    """独立 Humanizer：任意纯文本润色，无 JSON / 空投 schema。"""
    if not _llm_integration_ready():
        return jsonify({"ok": False, "error": "请先在设置中配置 LLM（Base URL + API Key）。"}), 400
    body = request.get_json(silent=True) or {}
    raw_text = body.get("text") if body.get("text") is not None else body.get("input")
    try:
        text = validate_humanize_text(str(raw_text or ""))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    user_msg = build_humanize_user_message(text)
    try:
        output = _call_humanize_llm(build_standalone_humanizer_system_prompt(), user_msg, temperature=0.45)
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    if not output.strip():
        return jsonify({"ok": False, "error": "模型返回空内容，请重试或换模型。"}), 502
    return jsonify(
        {
            "ok": True,
            "output": output,
            "inputChars": len(text),
            "outputChars": len(output),
        }
    )


@app.route('/favicon.ico')
@app.route('/favicon.svg')   # 同时支持两个路径
def favicon():
    return send_from_directory(
        os.path.join(app.root_path, 'static'),
        'favicon.svg',                    # 文件名
        mimetype='image/svg+xml'          # 关键：SVG 要用这个 MIME 类型
    )

def _quiet_werkzeug_success_access_log() -> None:
    """关闭开发服务器对每个成功请求的 INFO 访问行，终端只保留 WARNING+ 与自定义错误块。"""
    for name in ("werkzeug", "werkzeug.serving"):
        logging.getLogger(name).setLevel(logging.WARNING)


if __name__ == "__main__":
    dev_reload = "--reload" in sys.argv
    if (not dev_reload) or _is_reloader_child_process():
        _ensure_analysis_schedule_started()
        _restore_run_sequence_schedule_from_store()
    port = int(HTTP_LISTEN_PORT)
    _quiet_werkzeug_success_access_log()
    app.run(
        host="127.0.0.1",
        port=port,
        debug=dev_reload,
        use_reloader=dev_reload,
    )
