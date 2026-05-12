from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppConfig:
    base_dir: Path
    default_db_path: Path
    default_analysis_db_path: Path
    max_chunks: int
    max_upload_html_utf16: int
    target_home_url: str
    default_upload_endpoint: str
    default_run_rounds: int
    max_run_rounds: int
    default_scroll_lines: int
    max_scroll_lines: int
    default_scroll_line_delta: int
    default_scroll_tick_sleep_sec: float
    default_scroll_tick_px: int
    default_after_open_delay_sec: int
    max_after_open_delay_sec: int
    default_close_task_timeout_sec: int
    default_capture_task_timeout_sec: int
    max_task_timeout_sec: int
    schedule_interval_sec_default: int
    openai_baseurl: str
    openai_key: str
    openai_model: str
    openai_providers: str
    analysis_timeout_sec: int
    analysis_max_tweets_hard: int
    analysis_max_chars: int
    analysis_trigger_min_tweets: int
    analysis_trigger_min_chars: int
    analysis_poll_sec: int
    telegram_bot_token: str
    telegram_chat_id: str
    agent_ws_heartbeat_interval_sec: int
    agent_ws_stale_after_sec: int


def load_app_config(base_dir: Path) -> AppConfig:
    """内置默认配置；集成项与运行参数以 Web 设置页持久化到 SQLite 为准，不读取 .env。"""
    data_dir = base_dir / "data"
    return AppConfig(
        base_dir=base_dir,
        default_db_path=data_dir / "x-agent.db",
        default_analysis_db_path=data_dir / "x-agent-analysis.db",
        max_chunks=200,
        max_upload_html_utf16=2_000_000,
        target_home_url="https://x.com/home",
        default_upload_endpoint="http://127.0.0.1:8787/upload",
        default_run_rounds=10,
        max_run_rounds=50,
        default_scroll_lines=100,
        max_scroll_lines=10_000,
        default_scroll_line_delta=-1,
        default_scroll_tick_sleep_sec=0.008,
        default_scroll_tick_px=72,
        default_after_open_delay_sec=3,
        max_after_open_delay_sec=120,
        default_close_task_timeout_sec=90,
        default_capture_task_timeout_sec=120,
        max_task_timeout_sec=600,
        schedule_interval_sec_default=900,
        openai_baseurl="",
        openai_key="",
        openai_model="gpt-5.5",
        openai_providers="",
        analysis_timeout_sec=120,
        analysis_max_tweets_hard=200,
        analysis_max_chars=12_000,
        analysis_trigger_min_tweets=20,
        analysis_trigger_min_chars=4000,
        analysis_poll_sec=900,
        telegram_bot_token="",
        telegram_chat_id="",
        agent_ws_heartbeat_interval_sec=15,
        agent_ws_stale_after_sec=45,
    )
