"""Prompt files per step (07-P5): one versioned artifact, loaded at startup.

Instructions live in markdown files next to this module - never inline at
call sites. The tier-1 budget (system + tools <= ~3,500 tokens) is asserted at
load time; a breach logs a warning instead of failing startup.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

PROMPT_VERSION = "2"
_TIER1_BUDGET_TOKENS = 3_500

_DIR = Path(__file__).parent


def load_prompt(name: str) -> str:
    """Load `prompts/<name>.md`; cached, byte-stable across turns (07-P4)."""
    path = _DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"prompt file missing: {path}")
    text = path.read_text(encoding="utf-8")
    tokens = max(len(text), 0) // 4
    if name == "supervisor" and tokens > _TIER1_BUDGET_TOKENS:
        logger.warning(
            "supervisor prompt is ~%d tokens (budget %d) - trim it (07-P6)",
            tokens, _TIER1_BUDGET_TOKENS,
        )
    return text
