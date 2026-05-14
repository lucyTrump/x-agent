import json
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


def ensure_analysis_db_schema(analysis_db_path: Path) -> None:
    with sqlite3.connect(analysis_db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS analysis_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ingest_batch_id INTEGER,
                collection_run_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                model TEXT NOT NULL,
                status TEXT NOT NULL,
                prompt_text TEXT NOT NULL,
                input_json TEXT NOT NULL,
                report_json TEXT NOT NULL DEFAULT '',
                raw_response_text TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                page_url TEXT,
                page_title TEXT,
                tweet_count INTEGER NOT NULL DEFAULT 0,
                telegram_status TEXT NOT NULL DEFAULT '',
                telegram_error TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_analysis_runs_created_at ON analysis_runs(created_at);
            CREATE INDEX IF NOT EXISTS idx_analysis_runs_batch ON analysis_runs(ingest_batch_id);
            """
        )
        analysis_columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(analysis_runs)").fetchall()
        }
        if "collection_run_id" not in analysis_columns:
            conn.execute("ALTER TABLE analysis_runs ADD COLUMN collection_run_id TEXT NOT NULL DEFAULT ''")
        if "telegram_status" not in analysis_columns:
            conn.execute("ALTER TABLE analysis_runs ADD COLUMN telegram_status TEXT NOT NULL DEFAULT ''")
        if "telegram_error" not in analysis_columns:
            conn.execute("ALTER TABLE analysis_runs ADD COLUMN telegram_error TEXT NOT NULL DEFAULT ''")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_analysis_runs_collection_run_id ON analysis_runs(collection_run_id, created_at)"
        )
        conn.commit()


def save_analysis_run(
    analysis_db_path: Path,
    *,
    ingest_batch_id: int,
    collection_run_id: str,
    created_at: str,
    model: str,
    status: str,
    prompt_text: str,
    input_payload: Dict[str, Any],
    report: Optional[Dict[str, Any]],
    raw_response_text: str,
    error_message: str,
    page_url: str,
    page_title: str,
    tweet_count: int,
) -> int:
    with sqlite3.connect(analysis_db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO analysis_runs (
                ingest_batch_id, collection_run_id, created_at, model, status, prompt_text, input_json,
                report_json, raw_response_text, error, page_url, page_title, tweet_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ingest_batch_id,
                collection_run_id,
                created_at,
                model,
                status,
                prompt_text,
                json.dumps(input_payload, ensure_ascii=False),
                json.dumps(report or {}, ensure_ascii=False),
                raw_response_text,
                error_message,
                page_url,
                page_title,
                tweet_count,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def load_latest_success_analysis_run(
    analysis_db_path: Path,
    *,
    ensure_schema: Callable[[], None],
    normalize_report: Callable[[Dict[str, Any]], Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not analysis_db_path.exists():
        return None

    ensure_schema()
    with sqlite3.connect(analysis_db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, ingest_batch_id, collection_run_id, input_json, report_json, page_url, page_title, tweet_count, status
            FROM analysis_runs
            WHERE status = 'success'
            ORDER BY datetime(created_at) DESC, id DESC
            LIMIT 1
            """
        ).fetchone()
    if row is None:
        return None

    try:
        report = normalize_report(json.loads(row["report_json"] or "{}"))
    except json.JSONDecodeError:
        report = normalize_report({})
    try:
        input_payload = json.loads(row["input_json"] or "{}")
    except json.JSONDecodeError:
        input_payload = {}

    return {
        "analysis_run_id": int(row["id"]),
        "ingest_batch_id": int(row["ingest_batch_id"] or 0),
        "tweet_count": int(row["tweet_count"] or 0),
        "metadata": {
            "url": str(row["page_url"] or ""),
            "title": str(row["page_title"] or ""),
            "collectionRunId": str(row["collection_run_id"] or ""),
            "sourceBatchIds": input_payload.get("source_batch_ids") or [],
        },
        "report": report,
    }


def load_latest_analysis_run_summary(
    analysis_db_path: Path,
    *,
    ensure_schema: Callable[[], None],
) -> Optional[sqlite3.Row]:
    if not analysis_db_path.exists():
        return None

    ensure_schema()
    with sqlite3.connect(analysis_db_path) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            """
            SELECT id, created_at, tweet_count, status, ingest_batch_id
            FROM analysis_runs
            ORDER BY datetime(created_at) DESC, id DESC
            LIMIT 1
            """
        ).fetchone()


def load_analysis_run_by_id(
    analysis_db_path: Path,
    *,
    run_id: int,
    ensure_schema: Callable[[], None],
) -> Optional[sqlite3.Row]:
    """按主键读取单条分析 run；不存在则返回 None。"""
    if not analysis_db_path.exists() or int(run_id) <= 0:
        return None

    ensure_schema()
    with sqlite3.connect(analysis_db_path) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            """
            SELECT id, ingest_batch_id, collection_run_id, created_at, model, status, input_json, report_json, error, page_url, page_title, tweet_count, telegram_status, telegram_error
            FROM analysis_runs
            WHERE id = ?
            LIMIT 1
            """,
            (int(run_id),),
        ).fetchone()


def load_recent_analysis_runs(
    analysis_db_path: Path,
    *,
    ensure_schema: Callable[[], None],
    limit: int,
    offset: int = 0,
) -> List[sqlite3.Row]:
    if not analysis_db_path.exists():
        return []

    ensure_schema()
    with sqlite3.connect(analysis_db_path) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            """
            SELECT id, ingest_batch_id, collection_run_id, created_at, model, status, input_json, report_json, error, page_url, page_title, tweet_count, telegram_status, telegram_error
            FROM analysis_runs
            ORDER BY datetime(created_at) DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, max(0, int(offset))),
        ).fetchall()


def update_analysis_run_telegram_result(
    analysis_db_path: Path,
    *,
    analysis_run_id: int,
    telegram_status: str,
    telegram_error: str,
) -> None:
    with sqlite3.connect(analysis_db_path) as conn:
        conn.execute(
            """
            UPDATE analysis_runs
            SET telegram_status = ?, telegram_error = ?
            WHERE id = ?
            """,
            (str(telegram_status or ""), str(telegram_error or ""), int(analysis_run_id)),
        )
        conn.commit()


def load_latest_success_input_json(
    analysis_db_path: Path,
    *,
    ensure_schema: Callable[[], None],
) -> Optional[Dict[str, Any]]:
    """取最近一次成功分析的 input_json，供 Prompt 预览。"""
    if not analysis_db_path.exists():
        return None

    ensure_schema()
    with sqlite3.connect(analysis_db_path) as conn:
        row = conn.execute(
            """
            SELECT input_json
            FROM analysis_runs
            WHERE status = 'success' AND length(trim(input_json)) > 2
            ORDER BY datetime(created_at) DESC, id DESC
            LIMIT 1
            """
        ).fetchone()
    if row is None:
        return None
    try:
        parsed = json.loads(row[0] or "{}")
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def load_analysis_run_count(
    analysis_db_path: Path,
    *,
    ensure_schema: Callable[[], None],
) -> int:
    if not analysis_db_path.exists():
        return 0

    ensure_schema()
    with sqlite3.connect(analysis_db_path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0])
