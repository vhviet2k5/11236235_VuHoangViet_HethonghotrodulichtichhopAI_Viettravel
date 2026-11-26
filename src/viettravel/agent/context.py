"""Context assembly: token estimation and within-turn compaction (03-D5..D7).

`compact_messages` enforces the within-turn transcript budget by skeletonizing
the OLDEST tool results first ("[earlier tool result omitted]"), never the
system message and never the most recent exchange. This formalises what the
60-message count trim could not see: one 6 kB tool result outweighs twenty
short turns.
"""

from __future__ import annotations

import logging
from typing import Any

from viettravel.config import get_settings

logger = logging.getLogger(__name__)

_OMITTED = "[earlier tool result omitted - ask the user or re-run the tool if needed]"


def estimate_tokens(text: str) -> int:
    """Cheap chars/4 estimate; good enough for budgeting (not billing)."""
    return max(len(text or ""), 0) // 4


def message_tokens(message: dict[str, Any]) -> int:
    content = message.get("content")
    if isinstance(content, str):
        return estimate_tokens(content)
    if content is not None:
        return estimate_tokens(str(content))
    return 0


def total_tokens(messages: list[dict[str, Any]]) -> int:
    return sum(message_tokens(m) for m in messages)


def compact_messages(
    messages: list[dict[str, Any]], budget_tokens: int | None = None
) -> list[dict[str, Any]]:
    """Return a budget-shaped copy of the turn transcript.

    Skeletonizes oldest tool results first; the system message (index 0) and
    the last two messages always stay verbatim. Never mutates the input.
    """
    if budget_tokens is None:
        budget_tokens = get_settings().agent_context_compact_tokens
    msgs = [dict(m) for m in messages]
    if total_tokens(msgs) <= budget_tokens:
        return msgs

    last_verbatim = max(len(msgs) - 2, 1)
    for i in range(1, last_verbatim):
        if msgs[i].get("role") == "tool" and msgs[i].get("content") != _OMITTED:
            msgs[i]["content"] = _OMITTED
            if total_tokens(msgs) <= budget_tokens:
                break

    logger.debug(
        "context compaction: %d -> %d est tokens over %d messages",
        total_tokens(messages), total_tokens(msgs), len(msgs),
    )
    return msgs
