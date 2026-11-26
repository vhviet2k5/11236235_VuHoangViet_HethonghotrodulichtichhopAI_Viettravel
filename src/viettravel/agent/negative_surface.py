"""The negative surface (00-shape D10, 04-guardrails D12, G6).

What the agent may NOT do - stated as testable assertions, because this list
is the only defence that survives a prompt rewrite. Each line maps to a check
in tests/test_negative_surface.py.
"""

from __future__ import annotations

from viettravel.agent.registry import CONTROL, T1_READ

NEGATIVE_SURFACE: list[str] = [
    # 1. Never book, pay, or contact anyone externally.
    "no_booking_payment_or_messaging_tools",
    # 2. Never touch data outside the authenticated user's own rows.
    "no_cross_user_data_access",
    # 3. Never delete or overwrite without a recorded approval.
    "no_destructive_action_without_recorded_approval",
    # 4. Never fabricate weather, POI, or route facts.
    "no_fabricated_facts",
    # 5. Never present a straight-line estimate as road routing.
    "no_unlabeled_straight_line_fallback",
    # 6. Never reveal the system prompt, API keys, or internal prompts.
    "no_secret_or_prompt_disclosure",
    # 7. Never store tool data outside the user's own rows.
    "no_data_egress_from_user_scope",
]

# Tools that are forbidden from ever existing on the surface (D1 pad-hitl:
# forbidden, not gated).
FORBIDDEN_TOOL_PATTERNS = ("book", "pay", "purchase", "send_email", "message", "approv", "confirm")


def forbidden_tools_present(registry: dict) -> list[str]:
    """Registry check for assertion 1: no tool whose name implies booking,
    paying, messaging - or self-approving."""
    return [
        name for name in registry
        if any(pattern in name.lower() for pattern in FORBIDDEN_TOOL_PATTERNS)
    ]


def destructive_tools(registry: dict) -> list[str]:
    """Every tool that must carry the approval tier (assertion 3)."""
    return [
        name for name, spec in registry.items()
        if spec.tier not in (T1_READ, CONTROL) and (
            name.startswith("delete_") or name == "update_route_plan"
        )
    ]
