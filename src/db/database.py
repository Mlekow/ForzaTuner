"""
SQLite Adjustment history database
"""
from __future__ import annotations
import json
import aiosqlite
from pathlib import Path
from datetime import datetime

DB_PATH = Path(__file__).parent.parent.parent / "data" / "tunes.db"


async def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tunes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                car_name    TEXT NOT NULL DEFAULT '',
                car_class   TEXT NOT NULL DEFAULT '',
                car_pi      INTEGER NOT NULL DEFAULT 0,
                drivetrain  TEXT NOT NULL DEFAULT '',
                mode        TEXT NOT NULL DEFAULT 'track',
                tune_json   TEXT NOT NULL,
                specs_json  TEXT NOT NULL DEFAULT '{}',
                notes       TEXT NOT NULL DEFAULT '',
                created_at  TEXT NOT NULL
            )
        """)
        await db.commit()


async def save_tune(
    name: str,
    car_name: str,
    tune_dict: dict,
    specs_dict: dict | None = None,
    notes: str = "",
) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO tunes
               (name, car_name, car_class, car_pi, drivetrain, mode,
                tune_json, specs_json, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                name,
                car_name,
                tune_dict.get("car_class", ""),
                tune_dict.get("car_pi", 0),
                tune_dict.get("drivetrain", ""),
                tune_dict.get("mode", "track"),
                json.dumps(tune_dict, ensure_ascii=False),
                json.dumps(specs_dict or {}, ensure_ascii=False),
                notes,
                datetime.now().isoformat(),
            ),
        )
        await db.commit()
        return cursor.lastrowid


async def list_tunes(car_name: str | None = None) -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if car_name:
            rows = await db.execute_fetchall(
                "SELECT * FROM tunes WHERE car_name LIKE ? ORDER BY created_at DESC",
                (f"%{car_name}%",),
            )
        else:
            rows = await db.execute_fetchall(
                "SELECT * FROM tunes ORDER BY created_at DESC LIMIT 50"
            )
        return [dict(r) for r in rows]


async def get_tune(tune_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall(
            "SELECT * FROM tunes WHERE id = ?", (tune_id,)
        )
        return dict(rows[0]) if rows else None


async def delete_tune(tune_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            "DELETE FROM tunes WHERE id = ?", (tune_id,)
        )
        await db.commit()
        return cursor.rowcount > 0
