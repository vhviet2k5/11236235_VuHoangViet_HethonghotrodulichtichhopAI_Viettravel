"""SQLite-backed repository: a local file database, user-scoped by query.

Replaces the Supabase/Postgres backend. There is no RLS here - every method
filters by the user_id the repository was constructed with, so one instance
can only ever touch one account's rows. The schema is created automatically
on first use (no migration files, no old data to carry over).
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

from viettravel.config import get_settings
from viettravel.storage.base import Repository
from viettravel.storage.models import (
    ChatMessage,
    ChatSession,
    Expense,
    RoutePlan,
    SavedPlan,
    Trip,
    TripUpdate,
)

SCHEMA = """
create table if not exists users (
    id text primary key,
    email text not null unique,
    password_hash text not null,
    is_admin integer not null default 0,
    created_at real not null
);
create table if not exists auth_tokens (
    token text primary key,
    user_id text not null references users(id) on delete cascade,
    created_at real not null,
    expires_at real not null
);
create table if not exists trips (
    id text primary key,
    user_id text not null,
    title text not null,
    destination text,
    status text not null default 'draft',
    start_date text,
    end_date text,
    followed integer not null default 0,
    budget real,
    notes text,
    final_plan_id text,
    created_at real not null
);
create index if not exists idx_trips_user on trips(user_id, created_at);
create table if not exists trip_members (
    trip_id text not null references trips(id) on delete cascade,
    user_id text not null references users(id) on delete cascade,
    role text not null default 'member',
    joined_at real not null,
    primary key (trip_id, user_id)
);
create index if not exists idx_trip_members_user on trip_members(user_id, joined_at);
create table if not exists trip_invites (
    id text primary key,
    trip_id text not null references trips(id) on delete cascade,
    code text not null unique,
    created_by text not null,
    active integer not null default 1,
    created_at real not null,
    expires_at real
);
create index if not exists idx_trip_invites_trip on trip_invites(trip_id, active);
create table if not exists trip_invite_responses (
    invite_id text not null references trip_invites(id) on delete cascade,
    user_id text not null references users(id) on delete cascade,
    status text not null,
    responded_at real not null,
    primary key (invite_id, user_id)
);
create table if not exists trip_polls (
    id text primary key,
    trip_id text not null references trips(id) on delete cascade,
    title text not null,
    kind text not null default 'destination',
    status text not null default 'open',
    created_by text not null,
    selected_option_id text,
    created_at real not null,
    closed_at real
);
create table if not exists trip_poll_options (
    id text primary key,
    poll_id text not null references trip_polls(id) on delete cascade,
    label text not null,
    plan_id text,
    position integer not null default 0
);
create table if not exists trip_poll_votes (
    poll_id text not null references trip_polls(id) on delete cascade,
    option_id text not null references trip_poll_options(id) on delete cascade,
    user_id text not null references users(id) on delete cascade,
    created_at real not null,
    primary key (poll_id, user_id)
);
create table if not exists expenses (
    id text primary key,
    user_id text not null,
    trip_id text not null,
    location text not null default '',
    description text not null default '',
    amount real not null,
    category text not null default 'other',
    spent_at text,
    payer_user_id text not null default '',
    participant_user_ids text not null default '[]',
    created_at real not null
);
create index if not exists idx_expenses_trip on expenses(user_id, trip_id);
create table if not exists plans (
    id text primary key,
    user_id text not null,
    trip_id text,
    version integer not null default 1,
    status text not null default 'suggested',
    payload text not null,
    created_at real not null
);
create table if not exists route_plans (
    id text primary key,
    user_id text not null,
    trip_id text unique,
    name text not null default '',
    origin text,
    destination text,
    stops text not null default '[]',
    geometry text not null default '[]',
    geometry_source text not null default 'osrm',
    corridor_km real not null default 15.0,
    total_distance_km real,
    total_duration_min real,
    optimize_order integer not null default 0,
    updated_at real not null
);
create table if not exists chat_sessions (
    id text primary key,
    user_id text not null,
    trip_id text,
    linked_trip_id text,
    title text not null default '',
    messages text not null default '[]',
    updated_at real not null
);
create table if not exists tool_idempotency (
    user_id text not null,
    tool text not null,
    key text not null,
    result text not null,
    created_at real not null,
    primary key (user_id, tool, key)
);
create table if not exists approval_log (
    id text primary key,
    user_id text not null,
    session_id text not null,
    turn_id text not null,
    tool text not null,
    args_json text not null default '{}',
    args_hash text not null default '',
    effect text not null default '',
    decision text not null default 'pending',
    feedback text not null default '',
    requested_at real not null,
    decided_at real
);
create index if not exists idx_approvals_session on approval_log(user_id, session_id);
create table if not exists place_meta (
    -- Admin-curated extras for catalog places: images, tags, description.
    -- Global content shared by every account, so unlike the tables above
    -- there is no user_id here.
    place_id text primary key,
    description text not null default '',
    tags text not null default '[]',
    images text not null default '[]',
    updated_at real not null,
    updated_by text not null default ''
);
create table if not exists custom_places (
    id text primary key,
    name text not null,
    address text not null default '',
    province_id text not null,
    lat real not null,
    lon real not null,
    kind text not null default 'attraction',
    popularity integer not null default 50,
    created_at real not null,
    created_by text not null default ''
);
create index if not exists idx_custom_places_province on custom_places(province_id, name);
create table if not exists app_settings (
    -- Admin-controlled runtime settings (see get_setting/set_setting).
    key text primary key,
    value text not null
);
"""

_initialized = False


def _migrate(conn: sqlite3.Connection) -> None:
    """Lightweight migrations for databases created before a column existed.

    `create table if not exists` cannot add columns to an existing table, and
    this project deliberately has no migration files - so new columns land
    here as idempotent ALTERs.
    """
    user_columns = {row["name"] for row in conn.execute("pragma table_info(users)")}
    if "is_admin" not in user_columns:
        conn.execute("alter table users add column is_admin integer not null default 0")
    trip_columns = {row["name"] for row in conn.execute("pragma table_info(trips)")}
    if "final_plan_id" not in trip_columns:
        conn.execute("alter table trips add column final_plan_id text")
    plan_columns = {row["name"] for row in conn.execute("pragma table_info(plans)")}
    if "status" not in plan_columns:
        conn.execute("alter table plans add column status text not null default 'suggested'")
    custom_place_columns = {
        row["name"] for row in conn.execute("pragma table_info(custom_places)")
    }
    if "address" not in custom_place_columns:
        conn.execute(
            "alter table custom_places add column address text not null default ''"
        )
    expense_columns = {
        row["name"] for row in conn.execute("pragma table_info(expenses)")
    }
    if "payer_user_id" not in expense_columns:
        conn.execute(
            "alter table expenses add column payer_user_id text not null default ''"
        )
        conn.execute("update expenses set payer_user_id = user_id")
    if "participant_user_ids" not in expense_columns:
        conn.execute(
            "alter table expenses add column participant_user_ids text not null default '[]'"
        )
    chat_columns = {row["name"] for row in conn.execute("pragma table_info(chat_sessions)")}
    if "title" not in chat_columns:
        conn.execute("alter table chat_sessions add column title text not null default ''")
    if "linked_trip_id" not in chat_columns:
        conn.execute("alter table chat_sessions add column linked_trip_id text")
    # Existing single-user trips already displayed their newest plan as final.
    conn.execute(
        """
        update trips set final_plan_id = (
            select p.id from plans p where p.trip_id = trips.id
            order by p.created_at desc limit 1
        ) where final_plan_id is null
        """
    )
    conn.execute(
        "update plans set status = 'finalized' where id in "
        "(select final_plan_id from trips where final_plan_id is not null)"
    )


def db_path() -> Path:
    path = Path(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    """Open a connection; the schema is guaranteed (created once per process)."""
    global _initialized
    conn = sqlite3.connect(db_path(), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma journal_mode = wal")
    conn.execute("pragma foreign_keys = on")
    if not _initialized:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
        _initialized = True
    return conn


def get_setting(key: str, default: str = "") -> str:
    """Read one app-wide setting (table app_settings)."""
    with closing(connect()) as conn:
        row = conn.execute(
            "select value from app_settings where key = ?", (key,)
        ).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            "insert into app_settings (key, value) values (?, ?) "
            "on conflict(key) do update set value = excluded.value",
            (key, value),
        )


def _trip_from_row(r: sqlite3.Row) -> Trip:
    return Trip(
        id=r["id"],
        user_id=r["user_id"],
        title=r["title"],
        destination=r["destination"],
        status=r["status"],
        start_date=r["start_date"],
        end_date=r["end_date"],
        followed=bool(r["followed"]),
        budget=r["budget"],
        notes=r["notes"],
        final_plan_id=r["final_plan_id"],
    )


def _expense_from_row(r: sqlite3.Row) -> Expense:
    try:
        participants = json.loads(r["participant_user_ids"] or "[]")
    except (TypeError, ValueError):
        participants = []
    return Expense(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        location=r["location"],
        description=r["description"],
        amount=r["amount"],
        category=r["category"],
        spent_at=r["spent_at"],
        payer_user_id=(r["payer_user_id"] or r["user_id"]),
        participant_user_ids=(
            participants if isinstance(participants, list) and participants
            else [r["user_id"]]
        ),
    )


def _plan_from_row(r: sqlite3.Row) -> SavedPlan:
    return SavedPlan(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        version=r["version"],
        status=r["status"],
        author_email=(r["author_email"] or "") if "author_email" in r.keys() else "",
        payload=json.loads(r["payload"]),
        created_at=r["created_at"],
    )


def _route_plan_from_row(r: sqlite3.Row) -> RoutePlan:
    return RoutePlan(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        name=r["name"],
        origin=json.loads(r["origin"]) if r["origin"] else None,
        destination=json.loads(r["destination"]) if r["destination"] else None,
        stops=json.loads(r["stops"]),
        geometry=json.loads(r["geometry"]),
        geometry_source=r["geometry_source"],
        corridor_km=r["corridor_km"],
        total_distance_km=r["total_distance_km"],
        total_duration_min=r["total_duration_min"],
        optimize_order=bool(r["optimize_order"]),
    )


def _chat_session_from_row(r: sqlite3.Row) -> ChatSession:
    return ChatSession(
        id=r["id"],
        user_id=r["user_id"],
        trip_id=r["trip_id"],
        messages=[ChatMessage(**m) for m in json.loads(r["messages"])],
    )


class SQLiteRepository(Repository):
    """Repository scoped to one account plus trips shared with that account."""

    def __init__(self, user_id: str) -> None:
        if not user_id:
            raise PermissionError("SQLiteRepository requires a user id")
        self._user_id = user_id

    @staticmethod
    def _role_in(conn: sqlite3.Connection, trip_id: str, user_id: str) -> str | None:
        row = conn.execute("select user_id from trips where id = ?", (trip_id,)).fetchone()
        if row is None:
            return None
        if row["user_id"] == user_id:
            return "owner"
        member = conn.execute(
            "select role from trip_members where trip_id = ? and user_id = ?",
            (trip_id, user_id),
        ).fetchone()
        return member["role"] if member else None

    def trip_role(self, trip_id: str) -> str | None:
        with closing(connect()) as conn:
            return self._role_in(conn, trip_id, self._user_id)

    def _require_trip_access(self, conn: sqlite3.Connection, trip_id: str) -> str:
        role = self._role_in(conn, trip_id, self._user_id)
        if role is None:
            raise PermissionError("Trip not found or access denied")
        return role

    def _require_trip_owner(self, conn: sqlite3.Connection, trip_id: str) -> None:
        if self._role_in(conn, trip_id, self._user_id) != "owner":
            raise PermissionError("Only the trip owner can perform this action")

    # ---------------------------------------------------------------- trips

    async def create_trip(self, trip: Trip) -> Trip:
        trip_id = uuid.uuid4().hex
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into trips (id, user_id, title, destination, status,
                                   start_date, end_date, followed, budget, notes, created_at)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trip_id,
                    self._user_id,
                    trip.title,
                    trip.destination,
                    trip.status,
                    trip.start_date,
                    trip.end_date,
                    int(trip.followed),
                    trip.budget,
                    trip.notes,
                    time.time(),
                ),
            )
        return trip.model_copy(update={"id": trip_id, "user_id": self._user_id})

    async def get_trip(self, trip_id: str) -> Trip | None:
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select * from trips t where t.id = ? and (
                    t.user_id = ? or exists (
                        select 1 from trip_members tm
                        where tm.trip_id = t.id and tm.user_id = ?
                    )
                )
                """,
                (trip_id, self._user_id, self._user_id),
            ).fetchone()
        return _trip_from_row(row) if row else None

    async def list_trips(self) -> list[Trip]:
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select distinct t.* from trips t
                left join trip_members tm on tm.trip_id = t.id
                where t.user_id = ? or tm.user_id = ?
                order by t.created_at desc
                """,
                (self._user_id, self._user_id),
            ).fetchall()
        return [_trip_from_row(r) for r in rows]

    async def update_trip(self, trip_id: str, patch: TripUpdate) -> Trip | None:
        fields = {k: v for k, v in patch.model_dump().items() if v is not None}
        if "followed" in fields:
            fields["followed"] = int(fields["followed"])
        if not fields:
            return await self.get_trip(trip_id)
        sets = ", ".join(f"{k} = ?" for k in fields)
        params = [*fields.values(), trip_id, self._user_id]
        with closing(connect()) as conn, conn:
            cur = conn.execute(f"update trips set {sets} where id = ? and user_id = ?", params)
            if cur.rowcount == 0:
                return None
        return await self.get_trip(trip_id)

    async def delete_trip(self, trip_id: str) -> bool:
        with closing(connect()) as conn, conn:
            # The UI's delete confirm promises plans and cost notes go too.
            conn.execute("delete from plans where trip_id = ? and user_id = ?", (trip_id, self._user_id))
            conn.execute("delete from expenses where trip_id = ? and user_id = ?", (trip_id, self._user_id))
            conn.execute(
                "update chat_sessions set linked_trip_id = null where linked_trip_id = ? and user_id = ?",
                (trip_id, self._user_id),
            )
            cur = conn.execute(
                "delete from trips where id = ? and user_id = ?", (trip_id, self._user_id)
            )
        return cur.rowcount > 0

    def list_trip_members(self, trip_id: str) -> list[dict]:
        with closing(connect()) as conn:
            self._require_trip_access(conn, trip_id)
            rows = conn.execute(
                """
                select u.id as user_id, u.email, 'owner' as role, t.created_at as joined_at
                from trips t join users u on u.id = t.user_id where t.id = ?
                union all
                select u.id as user_id, u.email, tm.role, tm.joined_at
                from trip_members tm join users u on u.id = tm.user_id
                where tm.trip_id = ?
                order by role desc, joined_at
                """,
                (trip_id, trip_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_trip_member(self, trip_id: str, email: str) -> dict:
        email = email.strip().lower()
        with closing(connect()) as conn, conn:
            self._require_trip_owner(conn, trip_id)
            user = conn.execute(
                "select id, email from users where lower(email) = ?", (email,)
            ).fetchone()
            if user is None:
                raise LookupError("No registered account uses this email")
            owner = conn.execute("select user_id from trips where id = ?", (trip_id,)).fetchone()
            if owner and owner["user_id"] == user["id"]:
                raise ValueError("The trip owner is already in the group")
            joined_at = time.time()
            conn.execute(
                "insert or ignore into trip_members (trip_id, user_id, role, joined_at) "
                "values (?, ?, 'member', ?)",
                (trip_id, user["id"], joined_at),
            )
            row = conn.execute(
                "select user_id, role, joined_at from trip_members where trip_id = ? and user_id = ?",
                (trip_id, user["id"]),
            ).fetchone()
        return {"user_id": user["id"], "email": user["email"], "role": row["role"], "joined_at": row["joined_at"]}

    def remove_trip_member(self, trip_id: str, member_user_id: str) -> bool:
        with closing(connect()) as conn, conn:
            self._require_trip_owner(conn, trip_id)
            cur = conn.execute(
                "delete from trip_members where trip_id = ? and user_id = ?",
                (trip_id, member_user_id),
            )
        return cur.rowcount > 0

    # ----------------------------------------------------- invites and votes

    def create_trip_invite(self, trip_id: str) -> dict:
        """Create (or return) one active share code for a group trip."""
        with closing(connect()) as conn, conn:
            self._require_trip_owner(conn, trip_id)
            existing = conn.execute(
                "select * from trip_invites where trip_id = ? and active = 1 "
                "and (expires_at is null or expires_at > ?) "
                "order by created_at desc limit 1", (trip_id, time.time()),
            ).fetchone()
            if existing is not None:
                return dict(existing)
            alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
            while True:
                code = "".join(secrets.choice(alphabet) for _ in range(8))
                if conn.execute(
                    "select 1 from trip_invites where code = ?", (code,)
                ).fetchone() is None:
                    break
            invite = {
                "id": uuid.uuid4().hex,
                "trip_id": trip_id,
                "code": code,
                "created_by": self._user_id,
                "active": 1,
                "created_at": time.time(),
                "expires_at": time.time() + 30 * 24 * 3600,
            }
            conn.execute(
                "insert into trip_invites "
                "(id, trip_id, code, created_by, active, created_at, expires_at) "
                "values (:id, :trip_id, :code, :created_by, :active, :created_at, :expires_at)",
                invite,
            )
        return invite

    def get_active_trip_invite(self, trip_id: str) -> dict | None:
        with closing(connect()) as conn:
            self._require_trip_owner(conn, trip_id)
            row = conn.execute(
                "select * from trip_invites where trip_id = ? and active = 1 "
                "and (expires_at is null or expires_at > ?) order by created_at desc limit 1",
                (trip_id, time.time()),
            ).fetchone()
        return dict(row) if row else None

    def get_invite_preview(self, code: str) -> dict | None:
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select i.id as invite_id, i.trip_id, i.code, i.active, i.expires_at,
                       t.title, t.destination, u.email as owner_email,
                       r.status as response_status
                from trip_invites i join trips t on t.id = i.trip_id
                join users u on u.id = t.user_id
                left join trip_invite_responses r
                  on r.invite_id = i.id and r.user_id = ?
                where upper(i.code) = upper(?)
                """,
                (self._user_id, code.strip()),
            ).fetchone()
        if row is None or not row["active"]:
            return None
        if row["expires_at"] is not None and row["expires_at"] <= time.time():
            return None
        return dict(row)

    def respond_to_trip_invite(self, code: str, accept: bool) -> dict:
        with closing(connect()) as conn, conn:
            row = conn.execute(
                "select i.*, t.user_id as owner_id from trip_invites i "
                "join trips t on t.id = i.trip_id where upper(i.code) = upper(?)",
                (code.strip(),),
            ).fetchone()
            if row is None or not row["active"] or (
                row["expires_at"] is not None and row["expires_at"] <= time.time()
            ):
                raise LookupError("Invitation not found or expired")
            if row["owner_id"] == self._user_id:
                raise ValueError("The trip owner cannot respond to their own invitation")
            previous = conn.execute(
                "select status from trip_invite_responses where invite_id = ? and user_id = ?",
                (row["id"], self._user_id),
            ).fetchone()
            if previous and previous["status"] == "accepted" and not accept:
                raise ValueError("An accepted invitation cannot be declined")
            response = "accepted" if accept else "declined"
            conn.execute(
                "insert into trip_invite_responses (invite_id, user_id, status, responded_at) "
                "values (?, ?, ?, ?) on conflict(invite_id, user_id) do update set "
                "status = excluded.status, responded_at = excluded.responded_at",
                (row["id"], self._user_id, response, time.time()),
            )
            if accept:
                conn.execute(
                    "insert or ignore into trip_members (trip_id, user_id, role, joined_at) "
                    "values (?, ?, 'member', ?)",
                    (row["trip_id"], self._user_id, time.time()),
                )
        return {"trip_id": row["trip_id"], "status": response}

    def list_invite_responses(self, trip_id: str) -> list[dict]:
        with closing(connect()) as conn:
            self._require_trip_owner(conn, trip_id)
            rows = conn.execute(
                """
                select u.email, r.status, r.responded_at
                from trip_invite_responses r
                join trip_invites i on i.id = r.invite_id
                join users u on u.id = r.user_id
                where i.trip_id = ? order by r.responded_at desc
                """, (trip_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_poll(self, trip_id: str, title: str, kind: str, options: list[dict]) -> dict:
        if kind not in {"destination", "itinerary"}:
            raise ValueError("Unsupported poll type")
        title = title.strip()
        if not title or len(title) > 160 or len(options) < 2 or len(options) > 12:
            raise ValueError("A poll needs a title and 2-12 options")
        with closing(connect()) as conn, conn:
            self._require_trip_owner(conn, trip_id)
            poll_id = uuid.uuid4().hex
            conn.execute(
                "insert into trip_polls (id, trip_id, title, kind, status, created_by, created_at) "
                "values (?, ?, ?, ?, 'open', ?, ?)",
                (poll_id, trip_id, title, kind, self._user_id, time.time()),
            )
            for position, option in enumerate(options):
                label = str(option.get("label", "")).strip()
                plan_id = option.get("plan_id") or None
                if not label or len(label) > 200:
                    raise ValueError("Every poll option needs a valid label")
                if plan_id and conn.execute(
                    "select 1 from plans where id = ? and trip_id = ?", (plan_id, trip_id)
                ).fetchone() is None:
                    raise LookupError("Plan suggestion not found")
                conn.execute(
                    "insert into trip_poll_options (id, poll_id, label, plan_id, position) "
                    "values (?, ?, ?, ?, ?)",
                    (uuid.uuid4().hex, poll_id, label, plan_id, position),
                )
        return self.get_poll(poll_id)

    def get_poll(self, poll_id: str) -> dict:
        with closing(connect()) as conn:
            poll = conn.execute("select * from trip_polls where id = ?", (poll_id,)).fetchone()
            if poll is None:
                raise LookupError("Poll not found")
            self._require_trip_access(conn, poll["trip_id"])
            return self._poll_from_conn(conn, poll)

    def _poll_from_conn(self, conn: sqlite3.Connection, poll: sqlite3.Row) -> dict:
        options = conn.execute(
            """
            select o.*, count(v.user_id) as vote_count
            from trip_poll_options o left join trip_poll_votes v on v.option_id = o.id
            where o.poll_id = ? group by o.id order by o.position
            """, (poll["id"],),
        ).fetchall()
        my_vote = conn.execute(
            "select option_id from trip_poll_votes where poll_id = ? and user_id = ?",
            (poll["id"], self._user_id),
        ).fetchone()
        return {
            **dict(poll),
            "options": [dict(option) for option in options],
            "my_option_id": my_vote["option_id"] if my_vote else None,
        }

    def list_trip_polls(self, trip_id: str) -> list[dict]:
        with closing(connect()) as conn:
            self._require_trip_access(conn, trip_id)
            polls = conn.execute(
                "select * from trip_polls where trip_id = ? order by created_at desc",
                (trip_id,),
            ).fetchall()
            return [self._poll_from_conn(conn, poll) for poll in polls]

    def vote_poll(self, poll_id: str, option_id: str) -> dict:
        with closing(connect()) as conn, conn:
            poll = conn.execute("select * from trip_polls where id = ?", (poll_id,)).fetchone()
            if poll is None:
                raise LookupError("Poll not found")
            self._require_trip_access(conn, poll["trip_id"])
            if poll["status"] != "open":
                raise ValueError("This poll is already closed")
            if conn.execute(
                "select 1 from trip_poll_options where id = ? and poll_id = ?",
                (option_id, poll_id),
            ).fetchone() is None:
                raise LookupError("Poll option not found")
            conn.execute(
                "insert into trip_poll_votes (poll_id, option_id, user_id, created_at) "
                "values (?, ?, ?, ?) on conflict(poll_id, user_id) do update set "
                "option_id = excluded.option_id, created_at = excluded.created_at",
                (poll_id, option_id, self._user_id, time.time()),
            )
            fresh = conn.execute("select * from trip_polls where id = ?", (poll_id,)).fetchone()
            return self._poll_from_conn(conn, fresh)

    def close_poll(self, poll_id: str, option_id: str) -> dict:
        with closing(connect()) as conn, conn:
            poll = conn.execute("select * from trip_polls where id = ?", (poll_id,)).fetchone()
            if poll is None:
                raise LookupError("Poll not found")
            self._require_trip_owner(conn, poll["trip_id"])
            if poll["status"] != "open":
                raise ValueError("This poll is already closed")
            option = conn.execute(
                "select * from trip_poll_options where id = ? and poll_id = ?",
                (option_id, poll_id),
            ).fetchone()
            if option is None:
                raise LookupError("Poll option not found")
            conn.execute(
                "update trip_polls set status = 'closed', selected_option_id = ?, closed_at = ? "
                "where id = ?", (option_id, time.time(), poll_id),
            )
            if poll["kind"] == "itinerary" and option["plan_id"]:
                conn.execute("update plans set status = 'suggested' where trip_id = ?", (poll["trip_id"],))
                conn.execute("update plans set status = 'finalized' where id = ?", (option["plan_id"],))
                conn.execute(
                    "update trips set final_plan_id = ? where id = ?",
                    (option["plan_id"], poll["trip_id"]),
                )
            fresh = conn.execute("select * from trip_polls where id = ?", (poll_id,)).fetchone()
            return self._poll_from_conn(conn, fresh)

    async def backfill_plan_trips(self) -> int:
        """Give every trip-less saved plan its own trip, so plans always show
        up in My Trips. Legacy plans were saved without trips when a chat had
        no trip context. Idempotent: only NULL-trip plans are touched."""
        with closing(connect()) as conn:
            rows = conn.execute(
                "select id, payload, created_at from plans where user_id = ? and trip_id is null",
                (self._user_id,),
            ).fetchall()
        linked = 0
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (ValueError, TypeError):
                payload = {}
            destination = payload.get("destination") or None
            title = payload.get("title") or (f"Chuyến đi {destination}" if destination else "Kế hoạch từ trợ lý")
            trip_id = uuid.uuid4().hex
            with closing(connect()) as conn, conn:
                conn.execute(
                    """
                    insert into trips (id, user_id, title, destination, status,
                                       start_date, end_date, followed, budget, notes, created_at)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (trip_id, self._user_id, title, destination, "planning",
                     None, None, 0, None, None, row["created_at"]),
                )
                conn.execute(
                    "update plans set trip_id = ? where id = ? and user_id = ?",
                    (trip_id, row["id"], self._user_id),
                )
            linked += 1
        return linked

    # -------------------------------------------------------------- expenses

    async def add_expense(self, expense: Expense) -> Expense:
        expense_id = expense.id or uuid.uuid4().hex
        with closing(connect()) as conn, conn:
            self._require_trip_access(conn, expense.trip_id)
            existing = conn.execute("select * from expenses where id = ?", (expense_id,)).fetchone()
            if existing:
                if existing["user_id"] != self._user_id or existing["trip_id"] != expense.trip_id:
                    raise ValueError("Expense request id already used")
                return _expense_from_row(existing)
            members = {
                row["user_id"] for row in conn.execute(
                    "select user_id from trips where id = ? union select user_id from trip_members where trip_id = ?",
                    (expense.trip_id, expense.trip_id),
                ).fetchall()
            }
            payer = expense.payer_user_id or self._user_id
            participants = list(dict.fromkeys(expense.participant_user_ids or [self._user_id]))
            if payer not in members or not participants or any(uid not in members for uid in participants):
                raise ValueError("Payer and participants must belong to the trip")
            try:
                conn.execute(
                    """
                    insert into expenses (id, user_id, trip_id, location, description,
                                          amount, category, spent_at, payer_user_id,
                                          participant_user_ids, created_at)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        expense_id,
                        self._user_id,
                        expense.trip_id,
                        expense.location,
                        expense.description,
                        expense.amount,
                        expense.category,
                        expense.spent_at,
                        payer,
                        json.dumps(participants),
                        time.time(),
                    ),
                )
            except sqlite3.IntegrityError:
                existing = conn.execute("select * from expenses where id = ?", (expense_id,)).fetchone()
                if existing and existing["user_id"] == self._user_id and existing["trip_id"] == expense.trip_id:
                    return _expense_from_row(existing)
                raise ValueError("Expense request id already used") from None
        return expense.model_copy(update={
            "id": expense_id, "user_id": self._user_id,
            "payer_user_id": payer, "participant_user_ids": participants,
        })

    async def list_expenses(self, trip_id: str) -> list[Expense]:
        with closing(connect()) as conn:
            self._require_trip_access(conn, trip_id)
            rows = conn.execute(
                """
                select * from expenses
                where trip_id = ?
                order by (spent_at is null), spent_at, created_at
                """,
                (trip_id,),
            ).fetchall()
        return [_expense_from_row(r) for r in rows]

    async def update_expense(self, expense_id: str, patch: dict) -> Expense | None:
        allowed = {
            "location", "description", "amount", "category", "spent_at",
            "payer_user_id", "participant_user_ids",
        }
        fields = {k: v for k, v in patch.items() if k in allowed and v is not None}
        if not fields:
            return None
        with closing(connect()) as conn, conn:
            existing = conn.execute(
                "select * from expenses where id = ? and user_id = ?",
                (expense_id, self._user_id),
            ).fetchone()
            if existing is None:
                return None
            members = {
                row["user_id"] for row in conn.execute(
                    "select user_id from trips where id = ? union select user_id from trip_members where trip_id = ?",
                    (existing["trip_id"], existing["trip_id"]),
                ).fetchall()
            }
            if "payer_user_id" in fields and fields["payer_user_id"] not in members:
                raise ValueError("Payer must belong to the trip")
            if "participant_user_ids" in fields:
                participants = list(dict.fromkeys(fields["participant_user_ids"]))
                if not participants or any(uid not in members for uid in participants):
                    raise ValueError("Participants must belong to the trip")
                fields["participant_user_ids"] = json.dumps(participants)
            sets = ", ".join(f"{k} = ?" for k in fields)
            params = [*fields.values(), expense_id, self._user_id]
            cur = conn.execute(
                f"update expenses set {sets} where id = ? and user_id = ?", params
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "select * from expenses where id = ? and user_id = ?",
                (expense_id, self._user_id),
            ).fetchone()
        return _expense_from_row(row) if row else None

    async def delete_expense(self, expense_id: str) -> bool:
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                "delete from expenses where id = ? and user_id = ?",
                (expense_id, self._user_id),
            )
        return cur.rowcount > 0

    @staticmethod
    def _totals(expenses: list[Expense]) -> dict[str, float]:
        by_loc: dict[str, float] = {}
        for e in expenses:
            key = e.location or "unassigned"
            by_loc[key] = round(by_loc.get(key, 0.0) + e.amount, 2)
        return dict(sorted(by_loc.items(), key=lambda kv: -kv[1]))

    # ----------------------------------------------------------- route plans

    @staticmethod
    def _route_plan_row(plan: RoutePlan) -> dict:
        """JSON columns for an upsert. Nulls are written, not dropped: a saved
        plan is a full replacement, so clearing an origin has to clear it."""
        dumped = plan.model_dump(mode="json")
        for key in ("origin", "destination", "stops", "geometry"):
            dumped[key] = json.dumps(dumped[key])
        dumped["optimize_order"] = int(plan.optimize_order)
        return {k: v for k, v in dumped.items() if k not in ("id", "user_id", "trip_id")}

    async def get_route_plan(self, trip_id: str) -> RoutePlan | None:
        with closing(connect()) as conn:
            self._require_trip_access(conn, trip_id)
            row = conn.execute(
                "select * from route_plans where trip_id = ? limit 1",
                (trip_id,),
            ).fetchone()
        return _route_plan_from_row(row) if row else None

    async def list_route_plans(self) -> list[RoutePlan]:
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select * from route_plans where user_id = ?
                order by updated_at desc limit 50
                """,
                (self._user_id,),
            ).fetchall()
        return [_route_plan_from_row(r) for r in rows]

    async def upsert_route_plan(self, plan: RoutePlan) -> RoutePlan:
        """One route plan per trip: update in place when one already exists."""
        row = self._route_plan_row(plan)
        with closing(connect()) as conn, conn:
            existing = None
            if plan.trip_id:
                existing = conn.execute(
                    "select id from route_plans where trip_id = ? and user_id = ?",
                    (plan.trip_id, self._user_id),
                ).fetchone()
            if existing is not None:
                sets = ", ".join(f"{k} = ?" for k in row)
                conn.execute(
                    f"update route_plans set {sets}, updated_at = ? where id = ?",
                    [*row.values(), time.time(), existing["id"]],
                )
                plan_id = existing["id"]
            else:
                plan_id = uuid.uuid4().hex
                row["updated_at"] = time.time()
                cols = ", ".join(("id", "user_id", "trip_id", *row))
                marks = ", ".join("?" for _ in range(3 + len(row)))
                conn.execute(
                    f"insert into route_plans ({cols}) values ({marks})",
                    [plan_id, self._user_id, plan.trip_id, *row.values()],
                )
            fresh = conn.execute(
                "select * from route_plans where id = ?", (plan_id,)
            ).fetchone()
        return _route_plan_from_row(fresh) if fresh else plan

    async def delete_route_plan(self, trip_id: str) -> bool:
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                "delete from route_plans where trip_id = ? and user_id = ?",
                (trip_id, self._user_id),
            )
        return cur.rowcount > 0

    # ----------------------------------------------------------------- plans

    async def save_plan(self, plan: SavedPlan) -> SavedPlan:
        return self.save_plan_sync(plan)

    def save_plan_sync(self, plan: SavedPlan) -> SavedPlan:
        plan_id = plan.id or uuid.uuid4().hex
        created_at = plan.created_at or time.time()
        with closing(connect()) as conn, conn:
            if plan.trip_id:
                # Keep accepting legacy/orphan plans created before trips became
                # mandatory.  When the referenced trip exists, however, only a
                # group participant may attach a suggestion to it.
                trip_exists = conn.execute(
                    "select 1 from trips where id = ?", (plan.trip_id,)
                ).fetchone()
                if trip_exists is not None:
                    self._require_trip_access(conn, plan.trip_id)
            conn.execute(
                """
                insert into plans (id, user_id, trip_id, version, status, payload, created_at)
                values (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    self._user_id,
                    plan.trip_id,
                    plan.version,
                    "suggested",
                    json.dumps(plan.payload, ensure_ascii=False),
                    created_at,
                ),
            )
        return plan.model_copy(update={
            "id": plan_id, "user_id": self._user_id, "status": "suggested", "created_at": created_at,
        })

    def list_plans(self) -> list[SavedPlan]:
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select p.*, u.email as author_email from plans p
                left join users u on u.id = p.user_id
                where p.user_id = ? or (
                    p.trip_id is not null and exists (
                        select 1 from trips t left join trip_members tm on tm.trip_id = t.id
                        where t.id = p.trip_id and (t.user_id = ? or tm.user_id = ?)
                    )
                )
                order by p.created_at desc limit 50
                """,
                (self._user_id, self._user_id, self._user_id),
            ).fetchall()
        return [_plan_from_row(r) for r in rows]

    def get_plan(self, plan_id: str) -> SavedPlan | None:
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select p.*, u.email as author_email from plans p
                left join users u on u.id = p.user_id
                where p.id = ? and (p.user_id = ? or exists (
                    select 1 from trips t left join trip_members tm on tm.trip_id = t.id
                    where t.id = p.trip_id and (t.user_id = ? or tm.user_id = ?)
                ))
                """,
                (plan_id, self._user_id, self._user_id, self._user_id),
            ).fetchone()
        return _plan_from_row(row) if row else None

    def list_trip_plans(self, trip_id: str) -> list[SavedPlan]:
        with closing(connect()) as conn:
            self._require_trip_access(conn, trip_id)
            rows = conn.execute(
                """
                select p.*, u.email as author_email from plans p
                left join users u on u.id = p.user_id
                where p.trip_id = ? order by p.created_at desc
                """,
                (trip_id,),
            ).fetchall()
        return [_plan_from_row(row) for row in rows]

    def get_finalized_plan(self, trip_id: str) -> SavedPlan | None:
        with closing(connect()) as conn:
            self._require_trip_access(conn, trip_id)
            row = conn.execute(
                """
                select p.*, u.email as author_email from trips t
                join plans p on p.id = t.final_plan_id
                left join users u on u.id = p.user_id
                where t.id = ?
                """,
                (trip_id,),
            ).fetchone()
        return _plan_from_row(row) if row else None

    def finalize_trip_plan(self, trip_id: str, plan_id: str) -> SavedPlan:
        with closing(connect()) as conn, conn:
            self._require_trip_owner(conn, trip_id)
            row = conn.execute(
                "select * from plans where id = ? and trip_id = ?", (plan_id, trip_id)
            ).fetchone()
            if row is None:
                raise LookupError("Plan suggestion not found")
            conn.execute("update plans set status = 'suggested' where trip_id = ?", (trip_id,))
            conn.execute("update plans set status = 'finalized' where id = ?", (plan_id,))
            conn.execute("update trips set final_plan_id = ? where id = ?", (plan_id, trip_id))
            fresh = conn.execute(
                """
                select p.*, u.email as author_email from plans p
                left join users u on u.id = p.user_id where p.id = ?
                """,
                (plan_id,),
            ).fetchone()
        return _plan_from_row(fresh)

    # ---------------------------------------------------------- chat sessions

    def linked_chat_trip_sync(self, session_id: str) -> str | None:
        with closing(connect()) as conn:
            row = conn.execute(
                """select c.linked_trip_id from chat_sessions c
                   join trips t on t.id = c.linked_trip_id and t.user_id = c.user_id
                   where c.id = ? and c.user_id = ?""",
                (session_id, self._user_id),
            ).fetchone()
        return row["linked_trip_id"] if row else None

    async def get_or_create_chat_trip(self, session_id: str, title: str, destination: str | None) -> Trip:
        """Atomically give a conversation one owned trip across all plan revisions."""
        with closing(connect()) as conn, conn:
            conn.execute("begin immediate")
            row = conn.execute(
                "select linked_trip_id from chat_sessions where id = ? and user_id = ?",
                (session_id, self._user_id),
            ).fetchone()
            if row and row["linked_trip_id"]:
                trip = conn.execute(
                    "select * from trips where id = ? and user_id = ?",
                    (row["linked_trip_id"], self._user_id),
                ).fetchone()
                if trip:
                    conn.execute(
                        "update trips set title = ?, destination = ? where id = ?",
                        (title, destination, trip["id"]),
                    )
                    return _trip_from_row(conn.execute("select * from trips where id = ?", (trip["id"],)).fetchone())
            trip_id = uuid.uuid4().hex
            now = time.time()
            conn.execute(
                """insert into trips (id, user_id, title, destination, status, created_at)
                   values (?, ?, ?, ?, 'planning', ?)""",
                (trip_id, self._user_id, title, destination, now),
            )
            if row:
                conn.execute(
                    "update chat_sessions set linked_trip_id = ? where id = ? and user_id = ?",
                    (trip_id, session_id, self._user_id),
                )
            else:
                conn.execute(
                    """insert into chat_sessions
                       (id, user_id, trip_id, linked_trip_id, messages, updated_at)
                       values (?, ?, null, ?, '[]', ?)""",
                    (session_id, self._user_id, trip_id, now),
                )
            return _trip_from_row(conn.execute("select * from trips where id = ?", (trip_id,)).fetchone())

    async def upsert_chat_session(self, session: ChatSession) -> ChatSession:
        return self.save_chat_session_sync(session)

    async def get_chat_session(self, session_id: str) -> ChatSession | None:
        return self.load_chat_session_sync(session_id)

    def save_chat_session_sync(self, session: ChatSession) -> ChatSession:
        session_id = session.id or uuid.uuid4().hex
        messages = json.dumps(
            [m.model_dump(mode="json") for m in session.messages], ensure_ascii=False
        )
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into chat_sessions (id, user_id, trip_id, messages, updated_at)
                values (?, ?, ?, ?, ?)
                on conflict(id) do update set
                    trip_id = excluded.trip_id,
                    messages = excluded.messages,
                    updated_at = excluded.updated_at
                """,
                (session_id, self._user_id, session.trip_id, messages, time.time()),
            )
        return session.model_copy(update={"id": session_id, "user_id": self._user_id})

    def load_chat_session_sync(self, session_id: str) -> ChatSession | None:
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from chat_sessions where id = ? and user_id = ?",
                (session_id, self._user_id),
            ).fetchone()
        return _chat_session_from_row(row) if row else None

    def list_chat_sessions_sync(self, limit: int = 50, trip_id: str | None = None) -> list[dict]:
        """Session metadata, newest first. A custom title overrides the first message."""
        with closing(connect()) as conn:
            rows = conn.execute(
                """
                select id, trip_id, title, messages, updated_at from chat_sessions
                where user_id = ? and trip_id is ? order by updated_at desc limit ?
                """,
                (self._user_id, trip_id, limit),
            ).fetchall()
        out = []
        for r in rows:
            try:
                msgs = json.loads(r["messages"])
            except (ValueError, TypeError):
                msgs = []
            title = next(
                (
                    m.get("content")
                    for m in msgs
                    if m.get("role") == "user" and isinstance(m.get("content"), str) and m["content"].strip()
                ),
                "",
            )
            out.append(
                {
                    "id": r["id"],
                    "trip_id": r["trip_id"],
                    "updated_at": r["updated_at"],
                    "title": r["title"] or title.strip()[:80],
                }
            )
        return out

    async def list_chat_sessions(self, limit: int = 50, trip_id: str | None = None) -> list[dict]:
        return self.list_chat_sessions_sync(limit, trip_id)

    def rename_chat_session_sync(self, session_id: str, title: str) -> bool:
        with closing(connect()) as conn, conn:
            cursor = conn.execute(
                "update chat_sessions set title = ? where id = ? and user_id = ?",
                (title, session_id, self._user_id),
            )
            return cursor.rowcount > 0

    # ------------------------------------------------------------ idempotency

    async def get_idempotent_result(self, tool: str, key: str) -> dict | None:
        """Prior result for a (tool, idempotency key) pair, or None (01-tools D10)."""
        with closing(connect()) as conn:
            row = conn.execute(
                "select result from tool_idempotency where user_id = ? and tool = ? and key = ?",
                (self._user_id, tool, key),
            ).fetchone()
        return json.loads(row["result"]) if row else None

    async def save_idempotent_result(self, tool: str, key: str, result: dict) -> None:
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into tool_idempotency (user_id, tool, key, result, created_at)
                values (?, ?, ?, ?, ?)
                on conflict(user_id, tool, key) do nothing
                """,
                (self._user_id, tool, key, json.dumps(result, ensure_ascii=False), time.time()),
            )

    # ------------------------------------------------------- approval ledger

    async def record_approval(self, rec) -> None:
        """Insert, or update by approval id (approval_log is append-only in
        spirit: decisions change the row, rows are never deleted before
        APPROVAL_LOG_DAYS)."""
        with closing(connect()) as conn, conn:
            conn.execute(
                """
                insert into approval_log (id, user_id, session_id, turn_id, tool,
                                          args_json, args_hash, effect, decision,
                                          feedback, requested_at, decided_at)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(id) do update set
                    decision = excluded.decision,
                    feedback = excluded.feedback,
                    decided_at = excluded.decided_at
                """,
                (
                    rec.approval_id, self._user_id, rec.session_id, rec.turn_id,
                    rec.tool, json.dumps(rec.args, ensure_ascii=False), rec.args_hash,
                    rec.effect, rec.decision, rec.feedback, rec.requested_at, rec.decided_at,
                ),
            )

    def _approval_from_row(self, r: sqlite3.Row):
        from viettravel.agent.approvals import ApprovalRecord

        return ApprovalRecord(
            approval_id=r["id"],
            session_id=r["session_id"],
            turn_id=r["turn_id"],
            tool=r["tool"],
            args=json.loads(r["args_json"]),
            args_hash=r["args_hash"],
            effect=r["effect"],
            decision=r["decision"],
            feedback=r["feedback"],
            requested_at=r["requested_at"],
            decided_at=r["decided_at"],
        )

    async def get_approval(self, approval_id: str):
        with closing(connect()) as conn:
            row = conn.execute(
                "select * from approval_log where id = ? and user_id = ?",
                (approval_id, self._user_id),
            ).fetchone()
        return self._approval_from_row(row) if row else None

    async def find_approval_decision(self, session_id: str, turn_id: str, tool: str, hash_: str):
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select * from approval_log
                where user_id = ? and session_id = ? and tool = ? and args_hash = ?
                  and decision != 'pending'
                order by requested_at desc limit 1
                """,
                (self._user_id, session_id, tool, hash_),
            ).fetchone()
        return self._approval_from_row(row) if row else None

    async def count_approval_denials(self, session_id: str, tool: str) -> int:
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select count(*) as n from approval_log
                where user_id = ? and session_id = ? and tool = ?
                  and decision in ('rejected', 'cancelled')
                """,
                (self._user_id, session_id, tool),
            ).fetchone()
        return int(row["n"]) if row else 0

    async def pending_approval_for_session(self, session_id: str):
        with closing(connect()) as conn:
            row = conn.execute(
                """
                select * from approval_log
                where user_id = ? and session_id = ? and decision = 'pending'
                order by requested_at desc limit 1
                """,
                (self._user_id, session_id),
            ).fetchone()
        return self._approval_from_row(row) if row else None

    # ------------------------------------------------------- retention (03-D12)

    async def cleanup_expired(self, session_ttl_days: int, approval_ttl_days: int) -> int:
        """Delete expired chat sessions and old approval records. Returns the
        number of rows removed; runs at server/CLI start."""
        cutoff_sessions = time.time() - session_ttl_days * 86_400
        cutoff_approvals = time.time() - approval_ttl_days * 86_400
        removed = 0
        with closing(connect()) as conn, conn:
            if session_ttl_days > 0:
                cur = conn.execute(
                    "delete from chat_sessions where user_id = ? and updated_at < ?",
                    (self._user_id, cutoff_sessions),
                )
                removed += cur.rowcount
            if approval_ttl_days > 0:
                cur = conn.execute(
                    """
                    delete from approval_log
                    where user_id = ? and decision != 'pending' and requested_at < ?
                    """,
                    (self._user_id, cutoff_approvals),
                )
                removed += cur.rowcount
        return removed

    async def delete_chat_session(self, session_id: str) -> bool:
        """Physical delete of one session (03-D14): the row is the only copy."""
        with closing(connect()) as conn, conn:
            cur = conn.execute(
                "delete from chat_sessions where id = ? and user_id = ?",
                (session_id, self._user_id),
            )
        return cur.rowcount > 0
