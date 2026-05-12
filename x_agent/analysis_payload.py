from typing import Any, Dict, List


def build_analysis_input(
    metadata: Dict[str, Any],
    rows: List[Dict[str, str]],
    *,
    max_tweets_hard: int,
    max_chars: int,
    normalize_whitespace,
) -> Dict[str, Any]:
    limited_rows: List[Dict[str, str]] = []
    total_chars = 0
    for row in rows[: max(1, max_tweets_hard)]:
        content = normalize_whitespace(row.get("content") or "")
        if not content:
            continue
        remaining = max(0, max_chars - total_chars)
        if remaining <= 0:
            break
        truncated_content = content[:remaining]
        total_chars += len(truncated_content)
        limited_rows.append(
            {
                "tweet_id": row.get("tweet_id") or "",
                "handle": row.get("handle") or "",
                "tweet_datetime": row.get("tweet_datetime") or "",
                "url": row.get("url") or "",
                "content": truncated_content,
            }
        )
    return {
        "page_title": str((metadata or {}).get("title") or ""),
        "page_url": str((metadata or {}).get("url") or ""),
        "collection_run_id": str((metadata or {}).get("collectionRunId") or ""),
        "source_batch_ids": [
            int(batch_id)
            for batch_id in ((metadata or {}).get("sourceBatchIds") or [])
            if str(batch_id).strip().isdigit()
        ],
        "tweet_count": len(limited_rows),
        "tweets": limited_rows,
    }
