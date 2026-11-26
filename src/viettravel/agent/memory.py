"""Conversation memory: message history + optional persistence."""

from __future__ import annotations

import uuid
from typing import Any

from viettravel.agent.context import estimate_tokens
from viettravel.config import get_settings
from viettravel.storage.models import ChatMessage, ChatSession


class ConversationMemory:
    def __init__(
        self,
        session_id: str | None = None,
        max_messages: int = 60,
        max_tokens: int | None = None,
    ) -> None:
        self.session_id = session_id or str(uuid.uuid4())
        self._messages: list[dict[str, Any]] = []
        self.max_messages = max_messages
        self.max_tokens = max_tokens  # resolved lazily from settings

    @property
    def messages(self) -> list[dict[str, Any]]:
        return self._messages

    def _token_budget(self) -> int:
        if self.max_tokens is None:
            self.max_tokens = get_settings().agent_history_token_budget
        return self.max_tokens

    def _trim(self) -> None:
        # Bound by count (hard ceiling) and by tokens (03-D5): one 6 kB tool
        # result outweighs twenty short turns, so a count alone is not a budget.
        while len(self._messages) > self.max_messages:
            if self._messages and self._messages[0]["role"] == "system":
                self._messages.pop(1)
            elif self._messages:
                self._messages.pop(0)
        total = sum(estimate_tokens(str(m.get("content") or "")) for m in self._messages)
        while total > self._token_budget() and len(self._messages) > 2:
            dropped = self._messages.pop(0)
            total -= estimate_tokens(str(dropped.get("content") or ""))

    def add(self, role: str, content: Any) -> None:
        self._messages.append({"role": role, "content": content})
        self._trim()

    def load_from_session(self, session: ChatSession) -> None:
        self.session_id = session.id or self.session_id
        self._messages = [m.model_dump() for m in session.messages]

    def to_chat_session(self, user_id: str) -> ChatSession:
        return ChatSession(
            id=self.session_id,
            user_id=user_id,
            messages=[ChatMessage(**m) for m in self._messages],
        )
