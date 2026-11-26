"""Render VietTravel JSON events into a Rich terminal UI."""

from __future__ import annotations

import json

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from viettravel.protocol.events import (
    AgentMessage,
    ApprovalRequest,
    ApprovalResult,
    AskUser,
    ErrorEvent,
    MapCard,
    PlanCard,
    Refusal,
    RouteCard,
    Status,
    Suggestion,
    TrafficAlert,
    VietTravelEvent,
    WeatherCard,
    serialize_event,
)

_VERDICT_STYLE = {"good": "green", "caution": "yellow", "bad": "red"}
_LEVEL_STYLE = {"low": "green", "medium": "yellow", "high": "red"}


class EventRenderer:
    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()

    def render(self, event: VietTravelEvent) -> None:
        handlers = {
            AgentMessage: self._agent_message,
            WeatherCard: self._weather_card,
            TrafficAlert: self._traffic_alert,
            PlanCard: self._plan_card,
            RouteCard: self._route_card,
            MapCard: self._map_card,
            AskUser: self._ask_user,
            Suggestion: self._suggestion,
            Status: self._status,
            ApprovalRequest: self._approval_request,
            ApprovalResult: self._approval_result,
            ErrorEvent: self._error,
            Refusal: self._refusal,
        }
        handler = handlers.get(type(event))
        if handler:
            handler(event)

    def _agent_message(self, e: AgentMessage) -> None:
        self.console.print(
            Panel(Markdown(e.text), title="[bold cyan]Agent[/]", border_style="cyan", padding=(0, 1))
        )

    def _weather_card(self, e: WeatherCard) -> None:
        style = _VERDICT_STYLE.get(e.verdict, "white")
        table = Table(show_header=True, header_style="bold", box=None, padding=(0, 1))
        table.add_column("Date")
        table.add_column("Temp")
        table.add_column("Rain %")
        table.add_column("Conditions")
        for d in e.days:
            table.add_row(
                str(d.get("date", "")),
                f"{d.get('temp_min', '?')}-{d.get('temp_max', '?')}C",
                str(d.get("rain_chance", "?")),
                str(d.get("conditions", "")),
            )
        self.console.print(
            Panel(
                table,
                title=f"[bold]Weather — {e.location}[/] [{style}]({e.verdict})[/]",
                subtitle=e.summary or None,
                border_style=style,
            )
        )

    def _traffic_alert(self, e: TrafficAlert) -> None:
        icon = {"low": ":white_check_mark:", "medium": ":warning:", "high": ":rotating_light:"}
        style = _LEVEL_STYLE.get(e.level, "white")
        self.console.print(
            f"  [{style}]{icon[e.level]} Traffic/crowds: {e.level.upper()}[/] — {e.reason} [dim]({e.source})[/]"
        )

    def _plan_card(self, e: PlanCard) -> None:
        body = []
        for day in e.days:
            lines = [f"[bold]{day.date}[/]" + (f" — {day.title}" if day.title else "")]
            for stop in day.stops:
                lines.append(f"  {stop.order}. [bold]{stop.name}[/] ~{stop.suggested_duration_hours}h")
                if stop.description:
                    lines.append(f"     [dim]{stop.description}[/]")
            if day.notes:
                lines.append(f"  [italic]Note: {day.notes}[/]")
            body.append("\n".join(lines))
        tips = ""
        if e.tips:
            tips = "\n\n[bold]Tips:[/]\n" + "\n".join(f" • {tip}" for tip in e.tips)
        self.console.print(
            Panel(
                "\n\n".join(body) + tips,
                title=f"[bold green]:pushpin: {e.title}[/]",
                subtitle=f"{e.destination}" + (f" | id={e.plan_id[:8]}" if e.plan_id else ""),
                border_style="green",
            )
        )

    def _route_card(self, e: RouteCard) -> None:
        rows = []
        for i, s in enumerate(e.stops):
            prefix = " → " if i else "Start: "
            rows.append(f"{prefix}[bold]{s.name}[/]")
        meta = f"Total: {e.total_distance_km:.1f} km"
        if e.total_duration_min:
            hours = e.total_duration_min / 60
            meta += f" | ~{hours:.1f} h travel"
        self.console.print(
            Panel(
                "\n".join(rows) + f"\n\n[dim]{meta}{' (optimized)' if e.order_optimized else ''}[/]",
                title="[bold magenta]Route[/]",
                border_style="magenta",
            )
        )

    def _map_card(self, e: MapCard) -> None:
        """The terminal has no map, so list what the web app would pin."""
        rows = []
        if e.origin:
            rows.append(f"[green]From:[/] [bold]{e.origin.name}[/]")
        for i, p in enumerate(e.places, 1):
            line = f"  {i}. [bold]{p.name}[/] [dim]({p.kind}"
            line += f", {p.province}" if p.province else ""
            if p.distance_from_route_km is not None:
                line += f", {p.distance_from_route_km:.0f} km off route"
            rows.append(line + ")[/]")
        if e.destination:
            rows.append(f"[green]To:[/] [bold]{e.destination.name}[/]")

        meta = []
        if e.total_distance_km:
            meta.append(f"{e.total_distance_km:.0f} km")
        if e.total_duration_min:
            meta.append(f"~{e.total_duration_min / 60:.1f} h")
        if e.geometry_source == "straight_line" and e.route_geometry:
            meta.append("estimated (no routing service)")
        if meta:
            # Blank spacer only when there is something above it to separate.
            rows.append(f"{chr(10) if rows else ''}[dim]{' | '.join(meta)}[/]")

        self.console.print(
            Panel(
                "\n".join(rows) or "[dim]no places[/]",
                title=f"[bold blue]Map: {e.title}[/]" if e.title else "[bold blue]Map[/]",
                border_style="blue",
            )
        )

    def _ask_user(self, e: AskUser) -> None:
        q = f"[bold yellow]? {e.question}[/]"
        for i, opt in enumerate(e.options, 1):
            q += f"\n   {i}. {opt.label}"
        self.console.print(Panel(q, border_style="yellow", padding=(0, 1)))

    def _suggestion(self, e: Suggestion) -> None:
        body = f"[bold]{e.text}[/]"
        if e.alternatives:
            body += "\nAlternatives:\n" + "\n".join(f" • {a}" for a in e.alternatives)
        self.console.print(Panel(Text.from_markup(body), title="Suggestion", border_style="blue"))

    def _status(self, e: Status) -> None:
        suffix = f" [dim]({e.reason})[/]" if e.reason else ""
        self.console.print(f"[dim]… {e.message}{suffix}[/]")

    def _approval_request(self, e: ApprovalRequest) -> None:
        args = json.dumps(e.args, ensure_ascii=False) if e.args else "{}"
        body = f"[bold]{e.tool}[/]\n[dim]{args}[/]\n\n{e.effect}"
        if not e.reversible:
            body += "\n[red]This cannot be undone.[/]"
        self.console.print(
            Panel(Text.from_markup(body), title="[bold red]Approval required[/]", border_style="red")
        )

    def _approval_result(self, e: ApprovalResult) -> None:
        style = {"approved": "green", "rejected": "red", "cancelled": "yellow", "expired": "yellow"}.get(
            e.decision, "white"
        )
        self.console.print(f"[{style}]✓ {e.tool}: {e.decision}[/]")

    def _error(self, e: ErrorEvent) -> None:
        self.console.print(f"[bold red]Error ({e.code})[/]: {e.message}")

    def _refusal(self, e: Refusal) -> None:
        self.console.print(Panel(e.message, title="[bold red]Refused[/]", border_style="red"))

    def render_raw_json(self, event: VietTravelEvent) -> None:
        """Emit the raw JSON line (for piping/logging/web integration)."""
        import sys

        sys.stdout.write(json.dumps(serialize_event(event), ensure_ascii=False) + "\n")
        sys.stdout.flush()
