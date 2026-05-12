import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


def get_pending_analysis_backlog(
    db_path: Path,
    *,
    ensure_db_schema: Callable[[], None],
    normalize_collection_run_id: Callable[[Any], str],
    iso_to_unix: Callable[[str], float],
    collection_run_id: Optional[str] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "pendingTweetCount": 0,
        "pendingAnalyzableTweetCount": 0,
        "pendingCharCount": 0,
        "oldestPendingAt": "",
        "oldestPendingUnix": 0.0,
    }
    if not db_path.exists():
        return out

    ensure_db_schema()
    normalized_collection_run_id = normalize_collection_run_id(collection_run_id)
    where_sql = "WHERE COALESCE(t.is_analyzed, 0) = 0"
    params: List[Any] = []
    if normalized_collection_run_id:
        where_sql += " AND b.collection_run_id = ?"
        params.append(normalized_collection_run_id)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS pending_tweet_count,
                SUM(CASE WHEN TRIM(COALESCE(content, '')) != '' THEN 1 ELSE 0 END) AS pending_analyzable_tweet_count,
                SUM(CASE WHEN TRIM(COALESCE(content, '')) != '' THEN LENGTH(content) ELSE 0 END) AS pending_char_count,
                MIN(
                    CASE
                        WHEN TRIM(COALESCE(content, '')) != '' THEN COALESCE(NULLIF(last_updated_at, ''), NULLIF(first_seen_at, ''))
                        ELSE NULL
                    END
                ) AS oldest_pending_at
            FROM tweets AS t
            JOIN ingest_batches AS b ON b.id = t.ingest_batch_id
            {where_sql}
            """,
            params,
        ).fetchone()

    if row is None:
        return out

    oldest_pending_at = str(row["oldest_pending_at"] or "")
    out.update(
        {
            "pendingTweetCount": int(row["pending_tweet_count"] or 0),
            "pendingAnalyzableTweetCount": int(row["pending_analyzable_tweet_count"] or 0),
            "pendingCharCount": int(row["pending_char_count"] or 0),
            "oldestPendingAt": oldest_pending_at,
            "oldestPendingUnix": iso_to_unix(oldest_pending_at),
        }
    )
    return out


def load_pending_tweets_for_analysis(
    db_path: Path,
    *,
    ensure_db_schema: Callable[[], None],
    normalize_collection_run_id: Callable[[Any], str],
    normalize_whitespace: Callable[[str], str],
    analysis_max_tweets_hard: int,
    analysis_max_chars: int,
    collection_run_id: Optional[str] = None,
    enforce_char_limit: bool = True,
) -> Optional[Dict[str, Any]]:
    if not db_path.exists():
        return None

    ensure_db_schema()
    normalized_collection_run_id = normalize_collection_run_id(collection_run_id)
    where_sql = "WHERE COALESCE(t.is_analyzed, 0) = 0"
    params: List[Any] = []
    if normalized_collection_run_id:
        where_sql += " AND b.collection_run_id = ?"
        params.append(normalized_collection_run_id)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"""
            SELECT
                t.tweet_id,
                t.handle,
                t.tweet_datetime,
                t.url,
                t.content,
                t.content_html,
                t.ingest_batch_id,
                t.last_updated_at,
                b.page_url,
                b.page_title,
                b.metadata_json,
                b.collection_run_id,
                b.received_at
            FROM tweets AS t
            JOIN ingest_batches AS b ON b.id = t.ingest_batch_id
            {where_sql}
            ORDER BY t.ingest_batch_id ASC, datetime(t.last_updated_at) DESC, t.tweet_id DESC
            """,
            params,
        ).fetchall()

    if not rows:
        return None

    selected_rows: List[Dict[str, Any]] = []
    selected_chars = 0
    source_batch_ids: List[int] = []
    metadata: Dict[str, Any] = {}
    primary_batch_id = 0

    for row in rows:
        content = normalize_whitespace(str(row["content"] or ""))
        if not content:
            continue
        if len(selected_rows) >= max(1, analysis_max_tweets_hard):
            break
        if enforce_char_limit and selected_chars >= analysis_max_chars:
            break

        remaining = max(0, analysis_max_chars - selected_chars) if enforce_char_limit else len(content)
        if enforce_char_limit and remaining <= 0:
            break

        selected_rows.append(
            {
                "tweet_id": str(row["tweet_id"] or ""),
                "handle": str(row["handle"] or ""),
                "tweet_datetime": str(row["tweet_datetime"] or ""),
                "url": str(row["url"] or ""),
                "content": str(row["content"] or ""),
                "content_html": str(row["content_html"] or ""),
            }
        )
        selected_chars += min(len(content), remaining) if enforce_char_limit else len(content)

        batch_id = int(row["ingest_batch_id"] or 0)
        if batch_id and batch_id not in source_batch_ids:
            source_batch_ids.append(batch_id)
        if not metadata:
            try:
                loaded_metadata = json.loads(row["metadata_json"] or "{}")
                if isinstance(loaded_metadata, dict):
                    metadata = loaded_metadata
            except json.JSONDecodeError:
                metadata = {}
            metadata["url"] = str(metadata.get("url") or row["page_url"] or "")
            metadata["title"] = str(metadata.get("title") or row["page_title"] or "")
            metadata["receivedAt"] = str(row["received_at"] or "")
            metadata["collectionRunId"] = str(row["collection_run_id"] or "")
            primary_batch_id = batch_id

    if not selected_rows:
        return None

    metadata["sourceBatchIds"] = source_batch_ids
    return {
        "ingest_batch_id": primary_batch_id,
        "source_batch_ids": source_batch_ids,
        "metadata": metadata,
        "rows": selected_rows,
    }


def run_pending_analysis_once(
    *,
    load_pending_tweets_for_analysis: Callable[..., Optional[Dict[str, Any]]],
    analyze_ingest_batch: Callable[[Dict[str, Any], List[Dict[str, str]], int], Dict[str, Any]],
    collection_run_id: Optional[str] = None,
    enforce_char_limit: bool = True,
) -> Dict[str, Any]:
    pending_selection = load_pending_tweets_for_analysis(
        collection_run_id,
        enforce_char_limit=enforce_char_limit,
    )
    if pending_selection is None:
        return {
            "ok": True,
            "analysisStatus": "idle",
            "analysisSummary": "",
            "analysisError": "",
            "telegramStatus": "skipped",
            "telegramError": "",
            "markedTweetCount": 0,
            "message": "暂无未分析推文",
        }

    result = analyze_ingest_batch(
        pending_selection.get("metadata") or {},
        pending_selection.get("rows") or [],
        int(pending_selection.get("ingest_batch_id") or 0),
    )
    return {
        "ok": result.get("analysisStatus") == "success",
        "ingestBatchId": int(pending_selection.get("ingest_batch_id") or 0),
        "sourceBatchIds": pending_selection.get("source_batch_ids") or [],
        **result,
    }


def dispatch_pending_analysis(
    *,
    run_pending_analysis_once: Callable[..., Dict[str, Any]],
    normalize_collection_run_id: Callable[[Any], str],
    trigger_source: str,
    trigger_reason: str,
    collection_run_id: Optional[str] = None,
    enforce_char_limit: bool = True,
    logger: Callable[[str], None],
    on_complete: Callable[[], None],
) -> None:
    try:
        result = run_pending_analysis_once(
            collection_run_id,
            enforce_char_limit=enforce_char_limit,
        )
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        logger(
            f"[analysis trigger {ts}] source={trigger_source} reason={trigger_reason} collection={normalize_collection_run_id(collection_run_id) or 'global'} status={result.get('analysisStatus')} batch={result.get('ingestBatchId', '—')} ok={result.get('ok')}"
        )
        if result.get("analysisError"):
            logger(f"[analysis trigger] detail: {result.get('analysisError')}")
    except Exception as exc:  # noqa: BLE001
        logger(f"[analysis trigger] exception: {exc}")
    finally:
        on_complete()


def maybe_trigger_analysis(
    *,
    trigger_source: str,
    normalize_collection_run_id: Callable[[Any], str],
    get_pending_analysis_backlog: Callable[[Optional[str]], Dict[str, Any]],
    get_analysis_trigger_state: Callable[[Dict[str, Any]], Dict[str, Any]],
    is_collection_running: Callable[[], bool],
    analysis_schedule_lock: Any,
    is_analysis_busy: Callable[[], bool],
    mark_dispatch_inflight: Callable[[bool], None],
    start_dispatch_thread: Callable[[str, str, Optional[str], bool], None],
    collection_run_id: Optional[str] = None,
    enforce_char_limit: bool = True,
    allow_during_collection: bool = False,
) -> Dict[str, Any]:
    normalized_collection_run_id = normalize_collection_run_id(collection_run_id)
    backlog = get_pending_analysis_backlog(normalized_collection_run_id or None)
    trigger_state = get_analysis_trigger_state(backlog)
    if is_collection_running() and not allow_during_collection:
        return {
            **trigger_state,
            "dispatchStarted": False,
            "dispatchBusy": False,
            "blockedByCollection": True,
        }
    with analysis_schedule_lock:
        busy = is_analysis_busy()
        if trigger_state.get("triggerReady") and not busy:
            mark_dispatch_inflight(True)
            start_dispatch_thread(
                trigger_source,
                str(trigger_state.get("triggerReason") or ""),
                normalized_collection_run_id or None,
                enforce_char_limit,
            )
            return {
                **trigger_state,
                "dispatchStarted": True,
                "dispatchBusy": False,
                "blockedByCollection": False,
            }
        return {
            **trigger_state,
            "dispatchStarted": False,
            "dispatchBusy": busy,
            "blockedByCollection": False,
        }
