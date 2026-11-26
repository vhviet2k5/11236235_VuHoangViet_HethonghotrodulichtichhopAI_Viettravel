"""Repository interface. Agent/planner code depends on this protocol only,
so the storage backend can be swapped (web backend, mocks for tests)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from viettravel.storage.models import ChatSession, SavedPlan, Trip


class Repository(ABC):
    @abstractmethod
    async def create_trip(self, trip: Trip) -> Trip: ...

    @abstractmethod
    async def get_trip(self, trip_id: str) -> Trip | None: ...

    @abstractmethod
    async def list_trips(self) -> list[Trip]: ...

    @abstractmethod
    async def save_plan(self, plan: SavedPlan) -> SavedPlan: ...

    @abstractmethod
    def list_plans(self) -> list[SavedPlan]: ...

    @abstractmethod
    def get_plan(self, plan_id: str) -> SavedPlan | None: ...

    @abstractmethod
    async def upsert_chat_session(self, session: ChatSession) -> ChatSession: ...

    @abstractmethod
    async def get_chat_session(self, session_id: str) -> ChatSession | None: ...
