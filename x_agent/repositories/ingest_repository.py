import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List


def ensure_ingest_db_schema(db_path: Path, *, baseline_at: str) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY NOT NULL,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS ingest_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at TEXT NOT NULL,
                collection_run_id TEXT NOT NULL DEFAULT '',
                page_url TEXT,
                page_title TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS tweets (
                tweet_id TEXT PRIMARY KEY NOT NULL,
                handle TEXT,
                tweet_datetime TEXT,
                url TEXT NOT NULL,
                content TEXT NOT NULL,
                content_html TEXT NOT NULL DEFAULT '',
                page_url TEXT,
                page_title TEXT,
                ingest_batch_id INTEGER REFERENCES ingest_batches(id),
                first_seen_at TEXT NOT NULL,
                last_updated_at TEXT NOT NULL,
                is_analyzed INTEGER NOT NULL DEFAULT 0,
                analyzed_at TEXT,
                last_analysis_run_id INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_tweets_last_updated ON tweets(last_updated_at);
            CREATE INDEX IF NOT EXISTS idx_tweets_handle ON tweets(handle);
            """
        )
        tweet_columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(tweets)").fetchall()
        }
        if "content_html" not in tweet_columns:
            conn.execute("ALTER TABLE tweets ADD COLUMN content_html TEXT NOT NULL DEFAULT ''")
        if "is_analyzed" not in tweet_columns:
            conn.execute("ALTER TABLE tweets ADD COLUMN is_analyzed INTEGER NOT NULL DEFAULT 0")
        if "analyzed_at" not in tweet_columns:
            conn.execute("ALTER TABLE tweets ADD COLUMN analyzed_at TEXT")
        if "last_analysis_run_id" not in tweet_columns:
            conn.execute("ALTER TABLE tweets ADD COLUMN last_analysis_run_id INTEGER")

        ingest_batch_columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(ingest_batches)").fetchall()
        }
        if "collection_run_id" not in ingest_batch_columns:
            conn.execute("ALTER TABLE ingest_batches ADD COLUMN collection_run_id TEXT NOT NULL DEFAULT ''")

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ingest_batches_collection_run_id ON ingest_batches(collection_run_id, id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tweets_is_analyzed ON tweets(is_analyzed, ingest_batch_id)"
        )

        baseline_key = "legacy_unanalyzed_baselined_v1"
        baseline_done = conn.execute(
            "SELECT value FROM app_meta WHERE key = ? LIMIT 1",
            (baseline_key,),
        ).fetchone()
        if baseline_done is None:
            conn.execute(
                """
                UPDATE tweets
                SET is_analyzed = 1,
                    analyzed_at = COALESCE(analyzed_at, ?)
                WHERE COALESCE(is_analyzed, 0) = 0
                """,
                (baseline_at,),
            )
            conn.execute(
                "INSERT INTO app_meta (key, value) VALUES (?, ?)",
                (baseline_key, baseline_at),
            )
        conn.commit()


def ingest_tweet_rows(
    db_path: Path,
    metadata: Dict[str, Any],
    rows: List[Dict[str, str]],
    *,
    now_iso: str,
) -> Dict[str, Any]:
    page_url = str((metadata or {}).get("url") or "")
    page_title = str((metadata or {}).get("title") or "")
    collection_run_id = str((metadata or {}).get("collectionRunId") or "").strip()
    meta_json = json.dumps(metadata or {}, ensure_ascii=False)

    inserted = 0
    updated = 0
    skipped_invalid_id = 0

    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO ingest_batches (received_at, collection_run_id, page_url, page_title, metadata_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (now_iso, collection_run_id, page_url, page_title, meta_json),
        )
        batch_id = cur.lastrowid

        upsert_sql = """
            INSERT INTO tweets (
                tweet_id, handle, tweet_datetime, url, content, content_html,
                page_url, page_title, ingest_batch_id, first_seen_at, last_updated_at,
                is_analyzed, analyzed_at, last_analysis_run_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(tweet_id) DO UPDATE SET
                handle = excluded.handle,
                tweet_datetime = excluded.tweet_datetime,
                url = excluded.url,
                content = excluded.content,
                content_html = excluded.content_html,
                page_url = excluded.page_url,
                page_title = excluded.page_title,
                ingest_batch_id = excluded.ingest_batch_id,
                last_updated_at = excluded.last_updated_at,
                is_analyzed = CASE
                    WHEN tweets.content IS NOT excluded.content OR tweets.content_html IS NOT excluded.content_html THEN 0
                    ELSE tweets.is_analyzed
                END,
                analyzed_at = CASE
                    WHEN tweets.content IS NOT excluded.content OR tweets.content_html IS NOT excluded.content_html THEN NULL
                    ELSE tweets.analyzed_at
                END,
                last_analysis_run_id = CASE
                    WHEN tweets.content IS NOT excluded.content OR tweets.content_html IS NOT excluded.content_html THEN NULL
                    ELSE tweets.last_analysis_run_id
                END
        """

        for row in rows:
            tweet_id = (row.get("tweet_id") or "").strip()
            if not tweet_id or not tweet_id.isdigit():
                skipped_invalid_id += 1
                continue

            cur.execute("SELECT 1 FROM tweets WHERE tweet_id = ?", (tweet_id,))
            existed = cur.fetchone() is not None

            cur.execute(
                upsert_sql,
                (
                    tweet_id,
                    row.get("handle") or "",
                    row.get("tweet_datetime") or "",
                    row.get("url") or f"https://x.com/i/web/status/{tweet_id}",
                    row.get("content") or "",
                    row.get("content_html") or "",
                    page_url,
                    page_title,
                    batch_id,
                    now_iso,
                    now_iso,
                    0,
                    None,
                    None,
                ),
            )
            if existed:
                updated += 1
            else:
                inserted += 1

        conn.commit()

    return {
        "ingestBatchId": batch_id,
        "tweetsParsed": len(rows),
        "tweetsInserted": inserted,
        "tweetsUpdated": updated,
        "tweetsSkippedInvalidId": skipped_invalid_id,
    }
