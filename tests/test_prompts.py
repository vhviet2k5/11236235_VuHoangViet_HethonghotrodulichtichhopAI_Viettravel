"""Prompt hygiene (07-P5/P6): files over inline strings, version constant."""

from __future__ import annotations

from pathlib import Path

from viettravel.agent.prompts import PROMPT_VERSION, load_prompt


def test_all_three_prompts_exist_and_load():
    for name in ("supervisor", "classifier", "summarizer"):
        text = load_prompt(name)
        assert text.strip(), name


def test_supervisor_prompt_is_cache_stable_and_structured():
    text = load_prompt("supervisor")
    # No per-turn values inside the prefix (P4).
    assert "{today}" not in text
    assert "YYYY" not in text
    # The four blocks (P8) plus the hierarchy + not-known rules (P3/P14).
    for marker in ("persona", "directives", "capabilities", "output contract",
                   "untrusted", "never fill"):
        assert marker in text


def test_prompt_version_is_a_real_constant():
    assert PROMPT_VERSION and PROMPT_VERSION != "0"


def test_no_inline_prompt_strings_in_agent_call_sites():
    """Grep-guard: system prompts live in files, not in code (P5)."""
    for rel in ("supervisor.py", "guardrails.py"):
        src = (Path("src/viettravel/agent") / rel).read_text(encoding="utf-8")
        assert 'SYSTEM_PROMPT = """' not in src, rel
        assert "load_prompt(" in src, rel
