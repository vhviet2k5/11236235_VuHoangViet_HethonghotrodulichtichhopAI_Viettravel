"""Verdict engine: combines weather + crowd/news signals into one recommendation."""

from __future__ import annotations

from typing import Any

WEIGHTS = {"bad_weather": 3, "high_crowd": 2, "medium_crowd": 1}


def combine_verdict(weather: dict[str, Any], crowd: dict[str, Any]) -> dict[str, Any]:
    """weather: {verdict: good|caution|bad, summary}
    crowd: {level: low|medium|high, reasons}

    Returns {decision: go|caution|wait_or_alternative, reasons: [...]}
    """
    reasons: list[str] = []
    penalty = 0

    wv = weather.get("verdict", "good")
    if wv == "bad":
        penalty += WEIGHTS["bad_weather"]
        reasons.append(f"Weather: {weather.get('summary', 'poor conditions')}")
    elif wv == "caution":
        penalty += 1
        reasons.append(f"Weather: {weather.get('summary', 'unstable conditions')}")

    level = crowd.get("level", "low")
    if level == "high":
        penalty += WEIGHTS["high_crowd"]
    elif level == "medium":
        penalty += WEIGHTS["medium_crowd"]
    reasons.extend(crowd.get("reasons", []))

    if penalty >= 4:
        decision = "wait_or_alternative"
    elif penalty >= 2:
        decision = "caution"
    else:
        decision = "go"

    return {"decision": decision, "penalty": penalty, "reasons": reasons}
