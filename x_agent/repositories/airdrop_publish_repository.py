"""X 发布（空投两阶段）持久化：按 analysis_run_id 存 rank / draft，独立于端口与浏览器。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

_MISSING = object()


def ensure_airdrop_publish_db_schema(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS airdrop_publish_state (
                analysis_run_id INTEGER PRIMARY KEY NOT NULL,
                rank_json TEXT NOT NULL DEFAULT '{}',
                draft_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                posted_to_x_at TEXT NOT NULL DEFAULT ''
            );
            """
        )
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(airdrop_publish_state)").fetchall()}
        if "posted_to_x_at" not in cols:
            conn.execute(
                "ALTER TABLE airdrop_publish_state ADD COLUMN posted_to_x_at TEXT NOT NULL DEFAULT ''"
            )
        conn.commit()


def _parse_json_obj(raw: str) -> Dict[str, Any]:
    try:
        v = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return v if isinstance(v, dict) else {}


def load_airdrop_publish_state(db_path: Path, *, analysis_run_id: int) -> Optional[Dict[str, Any]]:
    if int(analysis_run_id) <= 0:
        return None
    ensure_airdrop_publish_db_schema(db_path)
    if not db_path.exists():
        return None
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT analysis_run_id, rank_json, draft_json, updated_at, posted_to_x_at
            FROM airdrop_publish_state
            WHERE analysis_run_id = ?
            """,
            (int(analysis_run_id),),
        ).fetchone()
    if row is None:
        return None
    posted = str(row[4] or "") if len(row) > 4 else ""
    return {
        "analysis_run_id": int(row[0]),
        "rank": _parse_json_obj(row[1]),
        "draft": _parse_json_obj(row[2]),
        "updated_at": str(row[3] or ""),
        "posted_to_x_at": posted,
    }


def upsert_airdrop_publish_state(
    db_path: Path,
    *,
    analysis_run_id: int,
    rank: Optional[Dict[str, Any]] = None,
    draft: Optional[Dict[str, Any]] = None,
    clear_draft: bool = False,
    updated_at: str,
    posted_to_x_at: Any = _MISSING,
) -> None:
    """读改写合并：只传需要更新的字段；clear_draft=True 时丢弃已有 draft。
    posted_to_x_at 默认保留原值；传入非 _MISSING 的字符串则写入（用于记录已点 Post to X）。
    """
    aid = int(analysis_run_id)
    ensure_airdrop_publish_db_schema(db_path)
    old_rank: Dict[str, Any] = {}
    old_draft: Dict[str, Any] = {}
    old_posted = ""
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT rank_json, draft_json, posted_to_x_at FROM airdrop_publish_state WHERE analysis_run_id = ?",
            (aid,),
        ).fetchone()
        if row:
            old_rank = _parse_json_obj(row[0])
            old_draft = _parse_json_obj(row[1])
            old_posted = str(row[2] or "") if len(row) > 2 else ""
    new_rank = rank if rank is not None else old_rank
    if clear_draft:
        new_draft: Dict[str, Any] = {}
    elif draft is not None:
        new_draft = draft
    else:
        new_draft = old_draft
    if posted_to_x_at is _MISSING:
        new_posted = old_posted
    else:
        new_posted = str(posted_to_x_at or "")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO airdrop_publish_state (analysis_run_id, rank_json, draft_json, updated_at, posted_to_x_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(analysis_run_id) DO UPDATE SET
                rank_json = excluded.rank_json,
                draft_json = excluded.draft_json,
                updated_at = excluded.updated_at,
                posted_to_x_at = excluded.posted_to_x_at
            """,
            (
                aid,
                json.dumps(new_rank, ensure_ascii=False),
                json.dumps(new_draft, ensure_ascii=False),
                updated_at,
                new_posted,
            ),
        )
        conn.commit()


def list_airdrop_posted_to_x_at(db_path: Path, *, analysis_run_ids: List[int]) -> Dict[int, str]:
    """返回 analysis_run_id → ISO 时间戳，仅包含已记录 Post to X 的条目。"""
    ids = sorted({int(x) for x in analysis_run_ids if int(x) > 0})
    if not ids:
        return {}
    ensure_airdrop_publish_db_schema(db_path)
    if not db_path.exists():
        return {}
    ids = ids[:120]
    placeholders = ",".join("?" * len(ids))
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT analysis_run_id, posted_to_x_at
            FROM airdrop_publish_state
            WHERE analysis_run_id IN ({placeholders})
              AND TRIM(COALESCE(posted_to_x_at, '')) != ''
            """,
            ids,
        ).fetchall()
    return {int(r[0]): str(r[1]) for r in rows if r and str(r[1] or "").strip()}
