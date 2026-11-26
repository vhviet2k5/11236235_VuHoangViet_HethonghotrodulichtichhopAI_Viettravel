"""Typed JSON event protocol.

Every agent response is a stream of these events. The CLI renders them with
Rich; the same JSON is the contract for the future Web app frontend.
Serialize with `event.model_dump(mode="json", exclude_none=True)`.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class EventBase(BaseModel):
    type: str


class AgentMessage(EventBase):
    type: Literal["agent_message"] = "agent_message"
    text: str
    lang: str = "en"


class WeatherCard(EventBase):
    type: Literal["weather_card"] = "weather_card"
    location: str
    date_range: str
    days: list[dict[str, Any]] = Field(default_factory=list)
    verdict: Literal["good", "caution", "bad"]
    summary: str = ""


class TrafficAlert(EventBase):
    type: Literal["traffic_alert"] = "traffic_alert"
    level: Literal["low", "medium", "high"]
    reason: str
    source: str = "news"


class PlanStop(BaseModel):
    name: str
    description: str = ""
    lat: float | None = None
    lon: float | None = None
    suggested_duration_hours: float = 1.5
    order: int = 0


class PlanDay(BaseModel):
    date: str
    title: str = ""
    notes: str = ""
    stops: list[PlanStop] = Field(default_factory=list)


class PlanCard(EventBase):
    type: Literal["plan_card"] = "plan_card"
    plan_id: str = ""
    # Trip the plan belongs to; every saved plan is backed by a trip.
    trip_id: str | None = None
    title: str
    destination: str
    days: list[PlanDay] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)


class RouteStop(BaseModel):
    name: str
    lat: float | None = None
    lon: float | None = None
    arrival_order: int = 0


class RouteLeg(BaseModel):
    from_stop: str
    to_stop: str
    distance_km: float = 0.0
    duration_min: float = 0.0


class RouteCard(EventBase):
    type: Literal["route_card"] = "route_card"
    stops: list[RouteStop] = Field(default_factory=list)
    legs: list[RouteLeg] = Field(default_factory=list)
    total_distance_km: float = 0.0
    total_duration_min: float = 0.0
    order_optimized: bool = True
    # Road polyline as [[lat, lon], ...], ready for Leaflet. Empty when the
    # route was never drawn; `straight_line` marks an offline estimate.
    geometry: list[list[float]] = Field(default_factory=list)
    geometry_source: Literal["osrm", "straight_line"] = "osrm"


class PlaceRef(BaseModel):
    """A catalog place as it travels to the UI and back."""

    id: str = ""
    name: str
    lat: float
    lon: float
    kind: str = "attraction"
    province: str = ""
    popularity: int = 0
    distance_from_route_km: float | None = None
    selected: bool = False


class MapCard(EventBase):
    """Anything the agent wants to show on a map: pins, a route, or both."""

    type: Literal["map_card"] = "map_card"
    title: str = ""
    places: list[PlaceRef] = Field(default_factory=list)
    origin: PlaceRef | None = None
    destination: PlaceRef | None = None
    route_geometry: list[list[float]] = Field(default_factory=list)
    geometry_source: Literal["osrm", "straight_line"] = "osrm"
    corridor_km: float | None = None
    total_distance_km: float | None = None
    total_duration_min: float | None = None


class AskUserOption(BaseModel):
    value: str
    label: str


class AskUser(EventBase):
    type: Literal["ask_user"] = "ask_user"
    question_id: str
    question: str
    options: list[AskUserOption] = Field(default_factory=list)
    free_text_allowed: bool = True


class Suggestion(EventBase):
    type: Literal["suggestion"] = "suggestion"
    kind: Literal["alternative_location", "better_dates", "go_ahead", "general"]
    text: str
    alternatives: list[str] = Field(default_factory=list)


class Status(EventBase):
    type: Literal["status"] = "status"
    message: str
    """Loop instrumentation: tool started, turn ended early, degraded mode."""
    reason: str | None = None
    """Termination/degradation reason when the status marks an end state
    (completed | max_iterations | token_budget | wall_clock | usd_budget |
    no_progress | approval_expired | agent_error)."""


class ApprovalRequest(EventBase):
    """A tier-3 action awaiting the user's decision.

    `args` is the literal payload that will execute (never a model-written
    paraphrase); `effect` is a deterministic, rule-built description of the
    consequence. Answer via the ask_user channel using `approval_id` as the
    question id."""
    type: Literal["approval_request"] = "approval_request"
    approval_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    effect: str
    reversible: bool = False


class ApprovalResult(EventBase):
    type: Literal["approval_result"] = "approval_result"
    approval_id: str
    tool: str
    decision: Literal["approved", "rejected", "cancelled", "expired"]
    feedback: str = ""


class ErrorEvent(EventBase):
    type: Literal["error"] = "error"
    code: str = "unknown"
    message: str


class Refusal(EventBase):
    type: Literal["refusal"] = "refusal"
    reason: Literal["off_topic", "harmful", "policy"]
    message: str


VietTravelEvent = (
    AgentMessage
    | WeatherCard
    | TrafficAlert
    | PlanCard
    | RouteCard
    | MapCard
    | AskUser
    | Suggestion
    | Status
    | ApprovalRequest
    | ApprovalResult
    | ErrorEvent
    | Refusal
)

EVENT_MODEL_MAP: dict[str, type[EventBase]] = {
    e.model_fields["type"].default: e
    for e in VietTravelEvent.__args__  # type: ignore[attr-defined]
}


def parse_event(data: dict[str, Any]) -> EventBase:
    """Deserialize a raw dict into the correct typed event."""
    event_type = data.get("type")
    model = EVENT_MODEL_MAP.get(event_type)
    if model is None:
        raise ValueError(f"Unknown event type: {event_type!r}")
    return model.model_validate(data)


def serialize_event(event: EventBase) -> dict[str, Any]:
    return event.model_dump(mode="json", exclude_none=True)
