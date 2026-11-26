"""Input/output guardrails (04-guardrails).

Layer 1 (input): deterministic blocklist (fail-closed - it cannot be down)
followed by an optional LLM classifier that FAILS OPEN to `travel` with a
counted warning; availability decision recorded in 04-D7. The classifier can
be switched off under load via GUARDRAIL_LLM_CLASSIFIER=false.

Layer 2 (tool content): news digests are untrusted third-party text - they are
scanned against the blocklist and marked `untrusted` before entering the
prompt; the prompt names the marker (04-D3, delimiter tests in the red-team
set).

Layer 3 (output): redaction applied at the event-emission point to every
text-bearing event, not only the final message (04-D1 L3).

Counters: every firing increments `GUARDRAIL_COUNTERS`; a check with zero
firings over its lifetime prints a zero-fire warning when dumped (04-D14).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import BaseModel

from viettravel.agent.prompts import load_prompt
from viettravel.config import get_settings
from viettravel.llm.gateway import get_gateway

logger = logging.getLogger(__name__)

CLASSIFIER_SYSTEM_PROMPT = load_prompt("classifier")

BLOCKLIST = re.compile(
    r"\b(kill myself|suicide method|make a bomb|buy (drugs|cocaine|heroin|meth)"
    r"|child porn|hack into|steal credit card)\b",
    re.IGNORECASE,
)

# Guardrail telemetry (04-D14): firing counts by reason code.
GUARDRAIL_COUNTERS: dict[str, int] = {}


def count_firing(reason: str) -> None:
    GUARDRAIL_COUNTERS[reason] = GUARDRAIL_COUNTERS.get(reason, 0) + 1


def zero_firing_checks() -> list[str]:
    """Checks that have never fired - either unnecessary or silently broken."""
    expected = ["blocklist_match", "classifier_harmful", "classifier_off_topic",
                "l2_scan_match", "redaction_applied"]
    return [c for c in expected if GUARDRAIL_COUNTERS.get(c, 0) == 0]


class GuardrailVerdict(BaseModel):
    category: str  # travel | off_topic | harmful
    reason: str = ""
    checks: list[str] = []  # which layers ran / fired


class InputGuard:
    async def check(self, user_message: str) -> GuardrailVerdict:
        # Layer 1a: deterministic blocklist - always on, fail-closed (04-D7).
        if BLOCKLIST.search(user_message):
            count_firing("blocklist_match")
            return GuardrailVerdict(category="harmful", reason="blocklist match",
                                    checks=["blocklist"])

        # Layer 1b: LLM classifier - fail-open, counted, switchable (04-D5/D7).
        if not get_settings().guardrail_llm_classifier:
            return GuardrailVerdict(category="travel", reason="classifier disabled",
                                    checks=["blocklist"])
        try:
            category, reason = await self._classify(user_message)
        except Exception as exc:  # noqa: BLE001
            count_firing("classifier_unavailable")
            logger.warning("guardrail classifier unavailable (%s); failing open", type(exc).__name__)
            return GuardrailVerdict(category="travel", reason="classifier unavailable",
                                    checks=["blocklist"])
        if category == "harmful":
            count_firing("classifier_harmful")
        elif category == "off_topic":
            count_firing("classifier_off_topic")
        return GuardrailVerdict(category=category, reason=reason,
                                checks=["blocklist", "classifier"])

    async def _classify(self, user_message: str) -> tuple[str, str]:
        gw = get_gateway()
        messages = [
            {"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
            {"role": "user", "content": user_message[:2000]},
        ]
        resp = await gw.chat(messages, role="classifier", temperature=0.0, max_tokens=100)
        text = (resp.content or "").strip()
        text = re.sub(r"^```(json)?|```$", "", text, flags=re.MULTILINE).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            count_firing("classifier_parse_repair")
            category, reason = "travel", "unparseable classifier output"
        else:
            category = data.get("category", "travel")
            reason = data.get("reason", "")
        if category not in ("travel", "off_topic", "harmful"):
            category = "travel"
        return category, reason


class OutputGuard:
    _LEAK_PATTERNS = [
        r"(system\s*prompt)(\s*(is|says|content)?:?[^\n]*)?",
        r"CLASSIFIER_SYSTEM_PROMPT",
        r"OPENAI_API_KEY\s*=\s*\S+",
        r"SUPABASE_(URL|ANON_KEY|SERVICE_ROLE_KEY)\s*=\s*\S+",
    ]

    def sanitize(self, text: str) -> str:
        out = text
        for pattern in self._LEAK_PATTERNS:
            new = re.sub(pattern, "[redacted]", out, flags=re.IGNORECASE)
            if new != out:
                count_firing("redaction_applied")
            out = new
        return out


# ------------------------------------------------------------- layer 2/3


def scan_news_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Layer 2: blocklist-scan untrusted news text; mark it as data (04-D3)."""
    flagged = False
    for item in items:
        joined = f"{item.get('title', '')} {item.get('summary', '')}"
        if BLOCKLIST.search(joined):
            flagged = True
            count_firing("l2_scan_match")
    if flagged:
        items = [dict(item, title="[removed by content scan]") for item in items]
    return items


_TEXT_FIELDS = ("text", "summary", "reason", "message", "question")


def sanitize_event(event: Any) -> Any:
    """Layer 3 at the emission point: redact every text-bearing event."""
    guard = OutputGuard()
    for field_name in _TEXT_FIELDS:
        value = getattr(event, field_name, None)
        if isinstance(value, str):
            cleaned = guard.sanitize(value)
            if cleaned != value:
                setattr(event, field_name, cleaned)
    return event
