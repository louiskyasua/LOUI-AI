"""Local SQLite conversation memory for LOUI."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Iterator

from app.intelligence.types import ChatMessage


class ConversationMemory:
    """Persist recent user/assistant turns locally on this computer."""

    def __init__(self, database_path: Path, *, max_messages: int = 60) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_messages = max(2, int(max_messages))
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_conversation_messages_id "
                "ON conversation_messages(id)"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                yield connection
        finally:
            connection.close()

    def add_message(self, message: ChatMessage) -> None:
        if message.role not in {"user", "assistant"} or not message.content.strip():
            return
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO conversation_messages(role, content) VALUES (?, ?)",
                (message.role, message.content[:100_000]),
            )
            connection.execute(
                """
                DELETE FROM conversation_messages
                WHERE id NOT IN (
                    SELECT id FROM conversation_messages
                    ORDER BY id DESC LIMIT ?
                )
                """,
                (self.max_messages,),
            )

    def recent_messages(self) -> list[ChatMessage]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT role, content FROM conversation_messages ORDER BY id DESC LIMIT ?",
                (self.max_messages,),
            ).fetchall()
        return [ChatMessage(role=role, content=content) for role, content in reversed(rows)]

    def clear(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM conversation_messages")
