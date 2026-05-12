import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_data_browser_page(
    db_path: Path,
    *,
    limit: int,
    offset: int,
    recent_batch_limit: int = 15,
) -> Dict[str, Any]:
    if not db_path.exists():
        return {"total": 0, "rows": [], "batches": []}

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        total = int(conn.execute("SELECT COUNT(*) FROM tweets").fetchone()[0])
        rows = conn.execute(
            """
            SELECT tweet_id, handle, tweet_datetime, url, content, content_html,
                   COALESCE(is_analyzed, 0) AS is_analyzed, last_updated_at
            FROM tweets
            ORDER BY datetime(last_updated_at) DESC, tweet_id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
        batches = conn.execute(
            """
            SELECT id, received_at, page_url, page_title
            FROM ingest_batches
            ORDER BY id DESC
            LIMIT ?
            """,
            (recent_batch_limit,),
        ).fetchall()
    return {"total": total, "rows": rows, "batches": batches}


def mark_tweets_analyzed(
    db_path: Path,
    tweet_ids: List[str],
    analysis_run_id: int,
    *,
    analyzed_at: str,
) -> int:
    normalized_ids = [str(tweet_id).strip() for tweet_id in tweet_ids if str(tweet_id).strip().isdigit()]
    if not normalized_ids:
        return 0

    placeholders = ",".join("?" for _ in normalized_ids)
    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            UPDATE tweets
            SET is_analyzed = 1,
                analyzed_at = ?,
                last_analysis_run_id = ?
            WHERE tweet_id IN ({placeholders})
            """,
            (analyzed_at, analysis_run_id, *normalized_ids),
        )
        conn.commit()
        return int(cur.rowcount or 0)


def load_ingest_batch_for_analysis(
    db_path: Path,
    ingest_batch_id: int,
    *,
    only_unanalyzed: bool,
    max_tweets_hard: int,
) -> Optional[Dict[str, Any]]:
    if not db_path.exists():
        return None

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        batch = conn.execute(
            """
            SELECT id, received_at, page_url, page_title, metadata_json
            FROM ingest_batches
            WHERE id = ?
            LIMIT 1
            """,
            (ingest_batch_id,),
        ).fetchone()
        if batch is None:
            return None

        where_sql = "WHERE ingest_batch_id = ?"
        params: List[Any] = [int(batch["id"])]
        if only_unanalyzed:
            where_sql += " AND COALESCE(is_analyzed, 0) = 0"
        rows = conn.execute(
            f"""
            SELECT tweet_id, handle, tweet_datetime, url, content, content_html
            FROM tweets
            {where_sql}
            ORDER BY datetime(last_updated_at) DESC, tweet_id DESC
            LIMIT ?
            """,
            (*params, max(1, max_tweets_hard)),
        ).fetchall()

    metadata: Dict[str, Any] = {}
    try:
        loaded_metadata = json.loads(batch["metadata_json"] or "{}")
        if isinstance(loaded_metadata, dict):
            metadata = loaded_metadata
    except json.JSONDecodeError:
        metadata = {}

    metadata["url"] = str(metadata.get("url") or batch["page_url"] or "")
    metadata["title"] = str(metadata.get("title") or batch["page_title"] or "")
    metadata["receivedAt"] = str(batch["received_at"] or "")

    normalized_rows = []
    for row in rows:
        normalized_rows.append(
            {
                "tweet_id": str(row["tweet_id"] or ""),
                "handle": str(row["handle"] or ""),
                "tweet_datetime": str(row["tweet_datetime"] or ""),
                "url": str(row["url"] or ""),
                "content": str(row["content"] or ""),
                "content_html": str(row["content_html"] or ""),
            }
        )

    return {
        "ingest_batch_id": int(batch["id"]),
        "metadata": metadata,
        "rows": normalized_rows,
    }


def load_latest_ingest_batch_for_analysis(
    db_path: Path,
    *,
    only_unanalyzed: bool,
    max_tweets_hard: int,
) -> Optional[Dict[str, Any]]:
    if not db_path.exists():
        return None

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        sql = "SELECT id FROM ingest_batches"
        if only_unanalyzed:
            sql += " WHERE EXISTS (SELECT 1 FROM tweets WHERE tweets.ingest_batch_id = ingest_batches.id AND COALESCE(tweets.is_analyzed, 0) = 0)"
        sql += " ORDER BY id DESC LIMIT 1"
        batch = conn.execute(sql).fetchone()
    if batch is None:
        return None
    return load_ingest_batch_for_analysis(
        db_path,
        int(batch["id"]),
        only_unanalyzed=only_unanalyzed,
        max_tweets_hard=max_tweets_hard,
    )


def load_next_unanalyzed_batch_for_analysis(
    db_path: Path,
    *,
    max_tweets_hard: int,
) -> Optional[Dict[str, Any]]:
    if not db_path.exists():
        return None

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        batch = conn.execute(
            """
            SELECT id
            FROM ingest_batches
            WHERE EXISTS (
                SELECT 1
                FROM tweets
                WHERE tweets.ingest_batch_id = ingest_batches.id
                  AND COALESCE(tweets.is_analyzed, 0) = 0
            )
            ORDER BY id ASC
            LIMIT 1
            """
        ).fetchone()
    if batch is None:
        return None
    return load_ingest_batch_for_analysis(
        db_path,
        int(batch["id"]),
        only_unanalyzed=True,
        max_tweets_hard=max_tweets_hard,
    )
