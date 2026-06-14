"""Persistent user memory for the web app.

The store prefers Supabase when configured and falls back to SQLite for local
development. Both backends expose the same small document-shaped user profile.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Protocol

import httpx

from job_agent import config


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class UserMemory:
    """Cloud-synced context used to personalize job search and advice."""

    user_id: str
    email: str = ""
    display_name: str = ""
    target_roles: list[str] = field(default_factory=list)
    preferred_locations: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    qualifications: list[str] = field(default_factory=list)
    hobbies: list[str] = field(default_factory=list)
    work_style: str = ""
    career_goals: str = ""
    notes: str = ""
    updated_at: str = field(default_factory=_utc_now)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "UserMemory":
        payload = dict(data)
        user_id = str(payload.get("user_id") or payload.get("id") or "").strip()
        if not user_id:
            raise ValueError("user_id is required")

        list_fields = [
            "target_roles",
            "preferred_locations",
            "skills",
            "qualifications",
            "hobbies",
        ]
        for key in list_fields:
            payload[key] = _clean_list(payload.get(key))

        return cls(
            user_id=user_id,
            email=str(payload.get("email") or "").strip(),
            display_name=str(payload.get("display_name") or "").strip(),
            target_roles=payload["target_roles"],
            preferred_locations=payload["preferred_locations"],
            skills=payload["skills"],
            qualifications=payload["qualifications"],
            hobbies=payload["hobbies"],
            work_style=str(payload.get("work_style") or "").strip(),
            career_goals=str(payload.get("career_goals") or "").strip(),
            notes=str(payload.get("notes") or "").strip(),
            updated_at=str(payload.get("updated_at") or _utc_now()),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class MemoryStore(Protocol):
    """Storage contract used by the FastAPI app."""

    def get(self, user_id: str) -> UserMemory | None:
        ...

    def save(self, memory: UserMemory) -> UserMemory:
        ...


class SQLiteMemoryStore:
    """Local development memory store."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config.OUTPUT_DIR / "job_agent_memory.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def get(self, user_id: str) -> UserMemory | None:
        with sqlite3.connect(self.path) as conn:
            row = conn.execute(
                "SELECT payload FROM user_memory WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if not row:
            return None
        return UserMemory.from_dict(json.loads(row[0]))

    def save(self, memory: UserMemory) -> UserMemory:
        memory.updated_at = _utc_now()
        payload = json.dumps(memory.to_dict(), ensure_ascii=False)
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                """
                INSERT INTO user_memory (user_id, payload, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (memory.user_id, payload, memory.updated_at),
            )
            conn.commit()
        return memory

    def _ensure_schema(self) -> None:
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_memory (
                    user_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()


class SupabaseMemoryStore:
    """Supabase REST-backed memory store.

    Expected table:
        job_user_memory(user_id text primary key, payload jsonb, updated_at timestamptz)
    """

    def __init__(self, url: str, service_role_key: str) -> None:
        self.url = url.rstrip("/")
        self.service_role_key = service_role_key
        self.table_url = f"{self.url}/rest/v1/job_user_memory"

    def get(self, user_id: str) -> UserMemory | None:
        response = httpx.get(
            self.table_url,
            params={"user_id": f"eq.{user_id}", "select": "payload"},
            headers=self._headers(),
            timeout=config.REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        rows = response.json()
        if not rows:
            return None
        return UserMemory.from_dict(rows[0]["payload"])

    def save(self, memory: UserMemory) -> UserMemory:
        memory.updated_at = _utc_now()
        payload = {
            "user_id": memory.user_id,
            "payload": memory.to_dict(),
            "updated_at": memory.updated_at,
        }
        response = httpx.post(
            self.table_url,
            headers={**self._headers(), "Prefer": "resolution=merge-duplicates"},
            json=payload,
            timeout=config.REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        return memory

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
            "Content-Type": "application/json",
        }


def get_memory_store() -> MemoryStore:
    """Return the configured memory store."""
    supabase_url = os.getenv("SUPABASE_URL", "").strip()
    supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if supabase_url and supabase_key:
        return SupabaseMemoryStore(supabase_url, supabase_key)
    return SQLiteMemoryStore()


def _clean_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = value.split(",")
    elif isinstance(value, list):
        raw_items = value
    else:
        return []

    items: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item).strip()
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        items.append(text)
    return items
