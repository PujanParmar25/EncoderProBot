"""
Persistent SQLite Storage for ENCODERXPRO Tasks, Settings, Auth & Delivery Records
"""

import json
import sqlite3
import threading
import time
from .config import DB_PATH, DEFAULT_META_AUTHOR, DEFAULT_META_TITLE


def default_task_settings() -> dict:
    return {
        # Stage 1: Video
        "ext": "MKV",            # MKV | MP4
        "bits": "8",             # 8 | 10
        "codec": "H.265",        # H.264 | H.265
        "crf": 24,               # 18..30
        "quality": "Source",     # Source | 1080p | 720p | 576p | 480p
        "tune": "Film",          # Film | Animation
        "preset": "SuperFast",   # UltraFast | SuperFast | VeryFast | Fast | Medium | Slow
        "fps": "Source",         # Source | NTSC | PAL | FILM | 23.976 | 30 | 60 | 90
        "aspect": "Source",      # Source | 16:9
        "cabac": False,          # True | False
        "reframe": "PASS",       # PASS | 4 | 8 | 16
        # Stage 2: Audio
        "audio_codec": "AAC",    # Source | E-AC3 | AC3 | AAC | OPUS | ALAC
        "audio_bitrate": "Source",  # Source | 400 | 320 | 256 | 224 | 192 | 160 | 128
        "sample_rate": "Source", # Source | 44.1 kHz | 48 kHz
        "channels": "Source",    # Source | 1.0 | 2.0 | 2.1 | 5.1 | 7.1
        # Stage 3: Metadata
        "meta_filename": "",
        "meta_title": DEFAULT_META_TITLE,
        "meta_author": DEFAULT_META_AUTHOR,
        "meta_video": "",
        "meta_prefix": "",
        "meta_suffix": "",
        # Stage 4: Extras & Output
        "upload_as": "Automatic",  # Automatic | Telegram File | DDL URL
        "tg_type": "Document",     # Document | Video (MKV->Document, MP4->Video)
    }


class Database:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self):
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    owner_id INTEGER NOT NULL,
                    source_type TEXT NOT NULL,
                    input_name TEXT NOT NULL,
                    input_url TEXT,
                    chat_id INTEGER,
                    message_id INTEGER,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress REAL DEFAULT 0.0,
                    settings_json TEXT NOT NULL,
                    output_path TEXT,
                    output_size INTEGER DEFAULT 0,
                    delivery_method TEXT,
                    delivery_ref TEXT,
                    error_msg TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS auth_users (
                    user_id INTEGER PRIMARY KEY,
                    role TEXT NOT NULL,
                    added_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS kv_store (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    # ---- Task Operations ----
    def create_task(
        self,
        task_id: str,
        owner_id: int,
        source_type: str,
        input_name: str,
        chat_id: int,
        message_id: int,
        input_url: str | None = None,
        settings: dict | None = None,
    ) -> dict:
        now = time.time()
        cfg = settings or default_task_settings()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tasks (
                    task_id, owner_id, source_type, input_name, input_url,
                    chat_id, message_id, status, stage, progress, settings_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'CONFIGURING', 'Video Settings', 0.0, ?, ?, ?)
                """,
                (task_id, owner_id, source_type, input_name, input_url, chat_id, message_id, json.dumps(cfg), now, now),
            )
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> dict | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["settings"] = json.loads(d["settings_json"])
            return d

    def update_task(self, task_id: str, **fields):
        if "settings" in fields:
            fields["settings_json"] = json.dumps(fields.pop("settings"))
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [task_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE tasks SET {cols} WHERE task_id = ?", vals)

    def list_tasks(self, statuses: tuple[str, ...] | None = None, limit: int = 50) -> list[dict]:
        with self._lock, self._connect() as conn:
            if statuses:
                placeholders = ",".join("?" for _ in statuses)
                rows = conn.execute(
                    f"SELECT * FROM tasks WHERE status IN ({placeholders}) ORDER BY created_at DESC LIMIT ?",
                    (*statuses, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            res = []
            for r in rows:
                d = dict(r)
                d["settings"] = json.loads(d["settings_json"])
                res.append(d)
            return res

    def count_by_status(self) -> dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) as cnt FROM tasks GROUP BY status").fetchall()
            return {r["status"]: r["cnt"] for r in rows}

    def mark_interrupted_on_startup(self) -> int:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE tasks
                SET status = 'INTERRUPTED', stage = 'Bot Restarted', updated_at = ?
                WHERE status IN ('QUEUED', 'DOWNLOADING', 'ENCODING', 'UPLOADING')
                """,
                (now,),
            )
            return cur.rowcount

    # ---- Auth Users (Owner-managed only) ----
    def add_auth_user(self, user_id: int, role: str = "auth"):
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO auth_users (user_id, role, added_at) VALUES (?, ?, ?)",
                (int(user_id), role, time.time()),
            )

    def remove_auth_user(self, user_id: int, role: str | None = None):
        with self._lock, self._connect() as conn:
            if role:
                conn.execute("DELETE FROM auth_users WHERE user_id = ? AND role = ?", (int(user_id), role))
            else:
                conn.execute("DELETE FROM auth_users WHERE user_id = ?", (int(user_id),))

    def get_auth_user_role(self, user_id: int) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT role FROM auth_users WHERE user_id = ?", (int(user_id),)).fetchone()
            return row["role"] if row else None


db = Database()
