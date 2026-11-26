"""Session module: owns conversation/persistence lifecycle, decoupled from agent and CLI."""

from viettravel.session.manager import (
    LocalSessionManager,
    SessionManager,
    new_session_id,
)

__all__ = ["LocalSessionManager", "SessionManager", "new_session_id"]
