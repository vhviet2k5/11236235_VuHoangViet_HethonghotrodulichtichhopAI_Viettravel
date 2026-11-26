"""Plan listing/showing views shared by CLI commands."""

from __future__ import annotations

from rich.console import Console
from rich.table import Table

from viettravel.i18n.translate import t
from viettravel.protocol.events import PlanCard
from viettravel.session.manager import LocalSessionManager


def print_plans(console: Console, sessions: LocalSessionManager) -> None:
    plans = sessions.list_plans()
    if not plans:
        console.print(t("plans.empty"), style="yellow")
        return
    table = Table(title=t("plans.header"), show_lines=False)
    table.add_column("ID")
    table.add_column("Title")
    table.add_column("Destination")
    table.add_column("Days")
    for p in plans:
        payload = p.payload
        table.add_row(
            p.id[:8],
            payload.get("title", "?"),
            payload.get("destination", "?"),
            str(len(payload.get("days", []))),
        )
    console.print(table)


def print_plan(console: Console, sessions: LocalSessionManager, plan_id_prefix: str) -> None:
    from viettravel.cli.renderer import EventRenderer

    for p in sessions.list_plans():
        if p.id.startswith(plan_id_prefix):
            card = PlanCard.model_validate(p.payload)
            EventRenderer(console).render(card)
            return
    console.print(f"No plan matching '{plan_id_prefix}'", style="red")
