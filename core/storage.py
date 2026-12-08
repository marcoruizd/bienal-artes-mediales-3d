"""Capa de persistencia dual: Supabase REST (producción) o SQLite local (pruebas)."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests


def _sqlite_path() -> Path:
    if os.environ.get("VERCEL"):
        return Path("/tmp/bienal_local.db")
    base = Path(__file__).resolve().parent.parent / "local_data"
    base.mkdir(parents=True, exist_ok=True)
    return base / "bienal.db"


class StorageBackend:
    """Abstrae Supabase REST API y SQLite local con una interfaz común."""

    def __init__(self) -> None:
        self.supabase_url = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
        self.supabase_key = os.environ.get("SUPABASE_SERVICE_KEY") or ""
        self.use_supabase = bool(self.supabase_url and self.supabase_key)
        if not self.use_supabase:
            self._init_sqlite()

    @property
    def backend_name(self) -> str:
        return "supabase" if self.use_supabase else "sqlite_local"

    def _headers(self, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.supabase_key,
            "Authorization": f"Bearer {self.supabase_key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _init_sqlite(self) -> None:
        db = _sqlite_path()
        with sqlite3.connect(db) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS captures (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    captured_at TEXT NOT NULL,
                    region TEXT NOT NULL,
                    hashtag TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    rank INTEGER NOT NULL,
                    tweet_count TEXT,
                    source TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_pieces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    capture_date TEXT NOT NULL,
                    hashtag TEXT NOT NULL,
                    region TEXT NOT NULL,
                    score REAL NOT NULL,
                    concept_slug TEXT NOT NULL,
                    concept_label TEXT NOT NULL,
                    svg_filename TEXT NOT NULL,
                    reasons TEXT NOT NULL,
                    context_synopsis TEXT DEFAULT '',
                    context_sources TEXT DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pendiente'
                )
                """
            )
            cols = {r[1] for r in conn.execute("PRAGMA table_info(daily_pieces)").fetchall()}
            if "context_synopsis" not in cols:
                conn.execute("ALTER TABLE daily_pieces ADD COLUMN context_synopsis TEXT DEFAULT ''")
            if "context_sources" not in cols:
                conn.execute("ALTER TABLE daily_pieces ADD COLUMN context_sources TEXT DEFAULT '[]'")
            conn.commit()

    def insert_captures(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        if self.use_supabase:
            resp = requests.post(
                f"{self.supabase_url}/rest/v1/captures",
                headers=self._headers("return=minimal"),
                json=rows,
                timeout=15,
            )
            resp.raise_for_status()
            return len(rows)

        with sqlite3.connect(_sqlite_path()) as conn:
            conn.executemany(
                """
                INSERT INTO captures (captured_at, region, hashtag, raw_text, rank, tweet_count, source)
                VALUES (:captured_at, :region, :hashtag, :raw_text, :rank, :tweet_count, :source)
                """,
                rows,
            )
            conn.commit()
        return len(rows)

    def get_recent_captures(self, hours: int = 24, limit: int = 300) -> list[dict[str, Any]]:
        since_iso = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        if self.use_supabase:
            resp = requests.get(
                f"{self.supabase_url}/rest/v1/captures",
                headers=self._headers(),
                params={
                    "select": "*",
                    "captured_at": f"gte.{since_iso}",
                    "order": "captured_at.desc,rank.asc",
                    "limit": str(limit),
                },
                timeout=15,
            )
            resp.raise_for_status()
            return resp.json()

        with sqlite3.connect(_sqlite_path()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT * FROM captures
                WHERE captured_at >= ?
                ORDER BY captured_at DESC, rank ASC
                LIMIT ?
                """,
                (since_iso, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def insert_daily_piece(self, piece: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "created_at": piece.get("created_at") or datetime.now(timezone.utc).isoformat(),
            "capture_date": piece.get("capture_date") or datetime.now(timezone.utc).date().isoformat(),
            "hashtag": piece["hashtag"],
            "region": piece["region"],
            "score": float(piece["score"]),
            "concept_slug": piece["concept_slug"],
            "concept_label": piece["concept_label"],
            "svg_filename": piece["svg_filename"],
            "reasons": piece.get("reasons", []),
            "context_synopsis": piece.get("context_synopsis", ""),
            "context_sources": piece.get("context_sources", []),
            "status": piece.get("status", "pendiente"),
        }
        if self.use_supabase:
            resp = requests.post(
                f"{self.supabase_url}/rest/v1/daily_pieces",
                headers=self._headers("return=representation"),
                json=payload,
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            return data[0] if data else payload

        sqlite_row = dict(payload)
        sqlite_row["reasons"] = json.dumps(payload["reasons"], ensure_ascii=False)
        sqlite_row["context_sources"] = json.dumps(payload["context_sources"], ensure_ascii=False)
        with sqlite3.connect(_sqlite_path()) as conn:
            cur = conn.execute(
                """
                INSERT INTO daily_pieces
                (created_at, capture_date, hashtag, region, score, concept_slug, concept_label, svg_filename, reasons, context_synopsis, context_sources, status)
                VALUES (:created_at, :capture_date, :hashtag, :region, :score, :concept_slug, :concept_label, :svg_filename, :reasons, :context_synopsis, :context_sources, :status)
                """,
                sqlite_row,
            )
            conn.commit()
            payload["id"] = cur.lastrowid
        return payload

    def get_recent_pieces(self, limit: int = 14) -> list[dict[str, Any]]:
        if self.use_supabase:
            resp = requests.get(
                f"{self.supabase_url}/rest/v1/daily_pieces",
                headers=self._headers(),
                params={"select": "*", "order": "created_at.desc", "limit": str(limit)},
                timeout=15,
            )
            resp.raise_for_status()
            return resp.json()

        with sqlite3.connect(_sqlite_path()) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM daily_pieces ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                if isinstance(item.get("reasons"), str):
                    item["reasons"] = json.loads(item["reasons"])
                if isinstance(item.get("context_sources"), str):
                    item["context_sources"] = json.loads(item["context_sources"])
                out.append(item)
            return out
