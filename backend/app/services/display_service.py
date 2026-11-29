"""In-memory relay for the customer-facing display.

Design
------
* One room per cashier and terminal: ``(business_id, user_id, terminal_id)``. Two cashiers sharing the
  same physical display cannot overwrite each other's carts because each
  cashier holds a different display code and push is rejected for any code
  that belongs to another room.
* A room's code is a capability: the public WebSocket only needs the code.
  Codes are random and scoped to one tenant + cashier.
* Rooms hold the latest snapshot, so a display that connects after the POS
  has already scanned items receives the current state immediately.
* The store is single-process and intentionally ephemeral: a backend restart
  invalidates outstanding codes and the POS creates a new session. A
  multi-worker deployment would need a shared broker (Redis pub/sub) before
  scaling out.

Nothing customer-identifying is stored here beyond the explicitly allow-listed
payload validated by :class:`app.schemas.display.DisplayData`.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from app.core.config import settings
from app.schemas.display import DisplayData

logger = logging.getLogger(__name__)

# No 0/O/1/I: the code is meant to be read from a POS screen and typed once.
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 8

_QUEUE_SIZE = 32
_MAX_SESSIONS = 500
_DEFAULT_HEARTBEAT_SECONDS = 20.0


class DisplaySessionNotFound(Exception):
    """The code is unknown, expired, or belongs to another tenant/cashier."""


def now_ms() -> int:
    return int(time.time() * 1000)


def heartbeat_message() -> dict[str, Any]:
    return {"type": "heartbeat", "ts": now_ms()}


def initial_data_for_business(business: Any) -> dict[str, Any]:
    """Smallest safe snapshot to show before the POS pushes a cart.

    ``business`` is a tenant-owned row, but it still goes through the same
    allow-list so a malformed logo URL can never reach the public screen.
    """
    if business is None:
        return {}
    candidate: dict[str, Any] = {
        "shop_name": getattr(business, "name", None) or "BillFlow"
    }
    if getattr(business, "currency", None):
        candidate["currency"] = business.currency
    if getattr(business, "logo_url", None):
        candidate["logo_url"] = business.logo_url
    try:
        return DisplayData.model_validate(candidate).relay_data()
    except PydanticValidationError:
        return {"shop_name": getattr(business, "name", None) or "BillFlow"}


@dataclass
class DisplayConnection:
    """One public WebSocket attached to a room."""

    queue: asyncio.Queue = field(
        default_factory=lambda: asyncio.Queue(maxsize=_QUEUE_SIZE)
    )
    closed: bool = False

    def enqueue(self, message: dict[str, Any]) -> None:
        if self.closed:
            return
        try:
            self.queue.put_nowait(message)
            return
        except asyncio.QueueFull:
            pass
        # A slow or wedged display must not stall the relay: discard the
        # oldest frame and keep the newest state.
        try:
            self.queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            logger.warning("Dropped display frame for a full queue")


@dataclass
class DisplaySession:
    code: str
    business_id: str
    user_id: str
    # Optional per-tab key so two POS tabs for the same cashier do not share
    # one room (an empty key keeps the original cashier-wide behavior).
    terminal_id: str = ""
    state: str = "idle"
    data: dict[str, Any] = field(default_factory=dict)
    updated_at_ms: int = field(default_factory=now_ms)
    connections: dict[int, DisplayConnection] = field(default_factory=dict)


class DisplayHub:
    """Thread-safe room registry with loop-aware fan-out."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, DisplaySession] = {}
        self._cashier_codes: dict[tuple[str, str, str], str] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self.heartbeat_seconds: float = max(
            1.0, float(settings.DISPLAY_HEARTBEAT_SECONDS)
        )

    # -- lifecycle ---------------------------------------------------------
    def reset(self) -> None:
        """Drop all rooms. Test helper; harmless in production."""
        with self._lock:
            for session in self._sessions.values():
                for connection in session.connections.values():
                    connection.closed = True
            self._sessions.clear()
            self._cashier_codes.clear()
            self._loop = None

    # -- rooms -------------------------------------------------------------
    def ensure_session(
        self,
        business_id: str,
        user_id: str,
        initial_data: dict[str, Any] | None = None,
        terminal_id: str = "",
    ) -> DisplaySession:
        """Return this terminal's room, creating one on first use.

        Reusing the code means a page refresh keeps the same display connected.
        A terminal id separates two POS tabs so their carts cannot overwrite
        each other; without one the room is shared per cashier.
        """
        with self._lock:
            key = (business_id, user_id, terminal_id)
            existing_code = self._cashier_codes.get(key)
            if existing_code:
                session = self._sessions.get(existing_code)
                if (
                    session is not None
                    and session.business_id == business_id
                    and session.user_id == user_id
                    and session.terminal_id == terminal_id
                ):
                    return session
                self._cashier_codes.pop(key, None)

            self._prune_locked()
            code = self._new_code_locked()
            session = DisplaySession(
                code=code,
                business_id=business_id,
                user_id=user_id,
                terminal_id=terminal_id,
                data=dict(initial_data or {}),
            )
            self._sessions[code] = session
            self._cashier_codes[key] = code
            return session

    def _new_code_locked(self) -> str:
        while True:
            code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
            if code not in self._sessions:
                return code

    def _prune_locked(self) -> None:
        """Evict the least-recently-used *disconnected* room at the cap.

        Active displays are never evicted: the cap is a memory guard, not a
        reason to drop a customer mid-sale.
        """
        if len(self._sessions) < _MAX_SESSIONS:
            return
        idle = (
            session
            for session in self._sessions.values()
            if not session.connections
        )
        oldest = min(idle, key=lambda item: item.updated_at_ms, default=None)
        if oldest is None:
            return
        self._sessions.pop(oldest.code, None)
        self._cashier_codes.pop(
            (oldest.business_id, oldest.user_id, oldest.terminal_id), None
        )

    def connected_clients(self, code: str) -> int:
        with self._lock:
            session = self._sessions.get(code.strip().upper())
            return len(session.connections) if session else 0

    def owned_clients(self, business_id: str, user_id: str, code: str) -> int:
        """Connected displays for a room the caller owns."""
        with self._lock:
            session = self._sessions.get(code.strip().upper())
            if (
                session is None
                or session.business_id != business_id
                or session.user_id != user_id
            ):
                raise DisplaySessionNotFound
            return len(session.connections)

    # -- WebSocket side ----------------------------------------------------
    def connect(
        self, code: str
    ) -> tuple[DisplayConnection, dict[str, Any]] | None:
        """Attach a socket and return ``(connection, snapshot)``.

        ``None`` means the code is unknown (or the room was reset); the caller
        should close the socket. Must be called from the serving event loop.
        """
        loop = asyncio.get_running_loop()
        normalized = code.strip().upper()
        with self._lock:
            session = self._sessions.get(normalized)
            if session is None:
                return None
            connection = DisplayConnection()
            session.connections[id(connection)] = connection
            self._loop = loop
            return connection, self._snapshot_locked(session)

    def disconnect(self, code: str, connection: DisplayConnection) -> None:
        normalized = code.strip().upper()
        connection.closed = True
        with self._lock:
            session = self._sessions.get(normalized)
            if session is not None:
                session.connections.pop(id(connection), None)

    def _snapshot_locked(self, session: DisplaySession) -> dict[str, Any]:
        return {
            "type": "snapshot",
            "state": session.state,
            "data": dict(session.data),
            "connected_clients": len(session.connections),
            "updated_at": session.updated_at_ms,
        }

    # -- POS side ----------------------------------------------------------
    def push(
        self,
        business_id: str,
        user_id: str,
        code: str,
        state: str,
        data: dict[str, Any],
    ) -> int:
        """Publish a validated state to this cashier's room.

        Raises :class:`DisplaySessionNotFound` for unknown codes *and* for
        codes owned by another tenant or cashier, so callers cannot probe
        other people's rooms.
        """
        normalized = code.strip().upper()
        with self._lock:
            session = self._sessions.get(normalized)
            if (
                session is None
                or session.business_id != business_id
                or session.user_id != user_id
            ):
                raise DisplaySessionNotFound

            session.state = state
            session.data = dict(data)
            session.updated_at_ms = now_ms()
            connections = list(session.connections.values())
            loop = self._loop

            message = {
                "type": "update",
                "state": state,
                "data": dict(data),
                "updated_at": session.updated_at_ms,
            }

        # Fan-out happens outside the lock. The POS endpoint is synchronous
        # and therefore runs in a worker thread, while queues belong to the
        # WebSocket event loop; call_soon_threadsafe bridges the two.
        if connections and loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._enqueue_all, connections, message)
            except RuntimeError:
                # Loop shut down between the check and the call; the next
                # snapshot still carries the latest state.
                logger.debug("Display loop closed before fan-out", exc_info=True)

        return len(connections)

    @staticmethod
    def _enqueue_all(
        connections: list[DisplayConnection], message: dict[str, Any]
    ) -> None:
        for connection in connections:
            connection.enqueue(message)


display_hub = DisplayHub()
