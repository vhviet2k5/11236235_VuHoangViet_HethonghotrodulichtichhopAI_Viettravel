import json

from rich.console import Console
from viettravel.cli.renderer import EventRenderer
from viettravel.protocol.events import (
    AgentMessage,
    AskUser,
    ErrorEvent,
    PlanCard,
    PlanDay,
    PlanStop,
    Refusal,
    RouteCard,
    Suggestion,
    Status,
    TrafficAlert,
    WeatherCard,
)


def _renderer() -> tuple[EventRenderer, Console]:
    buf = Console(file=None, width=100, force_terminal=False, no_color=True)
    # capture via record
    console = Console(width=100, record=True, force_terminal=False)
    return EventRenderer(console), console


def test_renderer_handles_every_event_type():
    renderer, console = _renderer()
    events = [
        AgentMessage(text="hi **there**"),
        WeatherCard(location="X", date_range="a..b", days=[], verdict="good"),
        TrafficAlert(level="high", reason="holiday"),
        PlanCard(title="T", destination="D", days=[
            PlanDay(date="2026-01-01", title="Day 1",
                    stops=[PlanStop(name="S1", order=1)])
        ], tips=["bring sunscreen"]),
        RouteCard(stops=[], legs=[], total_distance_km=12.3),
        AskUser(question_id="q", question="Which?", options=[]),
        Suggestion(kind="better_dates", text="go later"),
        Status(message="thinking"),
        ErrorEvent(code="x", message="boom"),
        Refusal(reason="harmful", message="cannot"),
    ]
    for e in events:
        renderer.render(e)  # must not raise


def test_render_raw_json_outputs_valid_json(capsys):
    from viettravel.protocol.events import serialize_event

    renderer, _ = _renderer()
    renderer.render_raw_json(AgentMessage(text="hello"))
    out = capsys.readouterr().out
    line = [l for l in out.splitlines() if l.strip()][0]
    assert json.loads(line)["text"] == "hello"
