import json
import sqlite3
from pathlib import Path
from typing import Any, Dict


def ensure_settings_db_schema(settings_db_path: Path) -> None:
    with sqlite3.connect(settings_db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY NOT NULL,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_settings_updated_at ON settings(updated_at);
            """
        )
        conn.commit()


def load_settings(settings_db_path: Path) -> Dict[str, Any]:
    with sqlite3.connect(settings_db_path) as conn:
        rows = conn.execute(
            "SELECT key, value_json FROM settings ORDER BY key ASC"
        ).fetchall()
    result: Dict[str, Any] = {}
    for key, value_json in rows:
        try:
            result[str(key)] = json.loads(value_json)
        except json.JSONDecodeError:
            result[str(key)] = value_json
    return result


def save_settings(settings_db_path: Path, values: Dict[str, Any], *, updated_at: str) -> None:
    with sqlite3.connect(settings_db_path) as conn:
        conn.executemany(
            """
            INSERT INTO settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            [
                (key, json.dumps(value, ensure_ascii=False), updated_at)
                for key, value in values.items()
            ],
        )
        conn.commit()
