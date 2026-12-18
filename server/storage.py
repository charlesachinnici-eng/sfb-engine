from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class MatchRecord:
    match_id: str
    seed: int
    enable_seeking_weapons: bool
    created_at: str
    scenario_id: str | None = None


@dataclass(frozen=True, slots=True)
class StoredCommand:
    id: int
    role: str
    command: str
    payload: dict[str, Any]
    created_at: str


class MatchStore:
    """Thread-safe SQLite store for matches, player tokens, and event-sourced commands."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS matches (
                    match_id TEXT PRIMARY KEY,
                    seed INTEGER NOT NULL,
                    enable_seeking_weapons INTEGER NOT NULL DEFAULT 1,
                    scenario_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS match_tokens (
                    match_id TEXT NOT NULL,
                    token TEXT NOT NULL,
                    role TEXT NOT NULL,
                    PRIMARY KEY (match_id, token),
                    FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS match_commands (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    command TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_match_commands_match_id
                    ON match_commands(match_id, id);
                """
            )
            cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(matches)").fetchall()}
            if "scenario_id" not in cols:
                self._conn.execute("ALTER TABLE matches ADD COLUMN scenario_id TEXT")

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def get_match(self, match_id: str) -> MatchRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT match_id, seed, enable_seeking_weapons, scenario_id, created_at "
                "FROM matches WHERE match_id = ?",
                (match_id,),
            ).fetchone()
        if row is None:
            return None
        return MatchRecord(
            match_id=row["match_id"],
            seed=int(row["seed"]),
            enable_seeking_weapons=bool(row["enable_seeking_weapons"]),
            scenario_id=row["scenario_id"],
            created_at=row["created_at"],
        )

    def create_match(
        self,
        match_id: str,
        seed: int,
        enable_seeking_weapons: bool = True,
        scenario_id: str | None = None,
    ) -> MatchRecord:
        now = self._now_iso()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO matches (match_id, seed, enable_seeking_weapons, scenario_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (match_id, seed, int(enable_seeking_weapons), scenario_id, now),
            )
        return MatchRecord(
            match_id=match_id,
            seed=seed,
            enable_seeking_weapons=enable_seeking_weapons,
            scenario_id=scenario_id,
            created_at=now,
        )

    def list_matches(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    m.match_id,
                    m.seed,
                    m.enable_seeking_weapons,
                    m.scenario_id,
                    m.created_at,
                    COUNT(c.id) AS command_count,
                    MAX(c.created_at) AS last_activity
                FROM matches m
                LEFT JOIN match_commands c ON m.match_id = c.match_id
                GROUP BY m.match_id
                ORDER BY COALESCE(MAX(c.created_at), m.created_at) DESC
                """
            ).fetchall()
        return [
            {
                "match_id": r["match_id"],
                "scenario_id": r["scenario_id"],
                "enable_seeking_weapons": bool(r["enable_seeking_weapons"]),
                "created_at": r["created_at"],
                "command_count": int(r["command_count"]),
                "last_activity": r["last_activity"] or r["created_at"],
            }
            for r in rows
        ]

    def delete_match(self, match_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM matches WHERE match_id = ?", (match_id,))

    def save_token(self, match_id: str, token: str, role: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO match_tokens (match_id, token, role) VALUES (?, ?, ?)",
                (match_id, token, role),
            )

    def load_tokens(self, match_id: str) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT token, role FROM match_tokens WHERE match_id = ?",
                (match_id,),
            ).fetchall()
        return {row["token"]: row["role"] for row in rows}

    def append_command(
        self,
        match_id: str,
        role: str,
        command: str,
        payload: dict[str, Any],
    ) -> int:
        now = self._now_iso()
        payload_json = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO match_commands (match_id, role, command, payload_json, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (match_id, role, command, payload_json, now),
            )
            return int(cur.lastrowid)

    def load_commands(self, match_id: str) -> list[StoredCommand]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, role, command, payload_json, created_at "
                "FROM match_commands WHERE match_id = ? ORDER BY id ASC",
                (match_id,),
            ).fetchall()
        return [
            StoredCommand(
                id=int(r["id"]),
                role=r["role"],
                command=r["command"],
                payload=json.loads(r["payload_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def close(self) -> None:
        with self._lock:
            self._conn.close()