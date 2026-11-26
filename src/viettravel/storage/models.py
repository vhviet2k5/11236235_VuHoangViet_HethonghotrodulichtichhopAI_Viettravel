"""Domain models for persistence."""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field


class Trip(BaseModel):
    id: str = ""
    user_id: str = ""
    title: str
    destination: str | None = None
    status: str = "draft"
    start_date: str | None = None
    end_date: str | None = None
    followed: bool = False
    budget: float | None = None
    notes: str | None = None
    final_plan_id: str | None = None


TRIP_STATUSES = ("draft", "planning", "ongoing", "completed", "cancelled")


class TripUpdate(BaseModel):
    """Partial trip update; only set fields are applied."""

    title: str | None = None
    destination: str | None = None
    status: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    followed: bool | None = None
    budget: float | None = None
    notes: str | None = None


class Expense(BaseModel):
    id: str = ""
    user_id: str = ""
    trip_id: str
    location: str = ""
    description: str = ""
    amount: float
    category: str = "other"
    spent_at: str | None = None  # YYYY-MM-DD
    payer_user_id: str = ""
    participant_user_ids: list[str] = Field(default_factory=list)


EXPENSE_CATEGORIES = ("food", "transport", "ticket", "hotel", "shopping", "other")


class RouteStopRef(BaseModel):
    """One stop the user placed on the map planner."""

    id: str = ""  # catalog place id, empty for a manually dropped pin
    name: str
    lat: float
    lon: float
    kind: str = "attraction"
    province: str = ""
    order: int = 0


class RoutePlan(BaseModel):
    """A route the user built by hand on the map.

    Distinct from `SavedPlan`: that is a day-by-day itinerary the agent wrote,
    this is the geographic selection the user drew and can hand back to the
    agent for refinement.
    """

    id: str = ""
    user_id: str = ""
    trip_id: str | None = None
    name: str = ""
    origin: RouteStopRef | None = None
    destination: RouteStopRef | None = None
    stops: list[RouteStopRef] = Field(default_factory=list)
    geometry: list[list[float]] = Field(default_factory=list)
    geometry_source: str = "osrm"
    corridor_km: float = 15.0
    total_distance_km: float | None = None
    total_duration_min: float | None = None
    optimize_order: bool = False


class SavedPlan(BaseModel):
    id: str = ""
    trip_id: str | None = None
    user_id: str = ""
    version: int = 1
    status: str = "suggested"
    author_email: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: float = 0.0


class TripMember(BaseModel):
    user_id: str
    email: str
    role: str = "member"
    joined_at: float = 0.0


class ChatMessage(BaseModel):
    role: str
    content: Any  # str or list of content parts


class ChatSession(BaseModel):
    id: str = ""
    user_id: str = ""  # empty for anonymous/local sessions
    trip_id: str | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
