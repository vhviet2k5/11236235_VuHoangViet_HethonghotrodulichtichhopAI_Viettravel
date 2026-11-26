"""Route-plan endpoints: the map the user drew by hand, persisted per trip."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from viettravel.storage.models import RoutePlan, RouteStopRef
from viettravel.storage.sqlite_repo import SQLiteRepository

from .deps import RequestUser, get_request_user

router = APIRouter(prefix="/api")

MAX_STOPS = 50


class RoutePlanBody(BaseModel):
    name: str = ""
    origin: RouteStopRef | None = None
    destination: RouteStopRef | None = None
    stops: list[RouteStopRef] = Field(default_factory=list)
    geometry: list[list[float]] = Field(default_factory=list)
    geometry_source: str = "osrm"
    corridor_km: float = Field(default=15.0, gt=0, le=100)
    total_distance_km: float | None = None
    total_duration_min: float | None = None
    optimize_order: bool = False


def _repo(user: RequestUser) -> SQLiteRepository:
    return SQLiteRepository(user.user_id)


async def _trip_or_404(repo: SQLiteRepository, trip_id: str) -> None:
    if await repo.get_trip(trip_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trip not found")


@router.get("/route-plans")
async def list_route_plans(user: RequestUser = Depends(get_request_user)) -> list[dict[str, Any]]:
    return [p.model_dump(mode="json") for p in await _repo(user).list_route_plans()]


@router.get("/trips/{trip_id}/route-plan")
async def get_route_plan(
    trip_id: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any] | None:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    plan = await repo.get_route_plan(trip_id)
    # A trip with no map plan yet is a normal state, not an error.
    return plan.model_dump(mode="json") if plan else None


@router.put("/trips/{trip_id}/route-plan")
async def put_route_plan(
    trip_id: str, body: RoutePlanBody, user: RequestUser = Depends(get_request_user)
) -> dict[str, Any]:
    if len(body.stops) > MAX_STOPS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"At most {MAX_STOPS} stops")
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    if repo.trip_role(trip_id) != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the trip owner can edit the shared map")
    plan = RoutePlan(trip_id=trip_id, **body.model_dump())
    saved = await repo.upsert_route_plan(plan)
    return saved.model_dump(mode="json")


@router.delete("/trips/{trip_id}/route-plan")
async def delete_route_plan(
    trip_id: str, user: RequestUser = Depends(get_request_user)
) -> dict[str, bool]:
    repo = _repo(user)
    await _trip_or_404(repo, trip_id)
    if repo.trip_role(trip_id) != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the trip owner can delete the shared map")
    return {"deleted": await repo.delete_route_plan(trip_id)}
