"""Public WebSocket for the customer-facing display.

Path is deliberately outside the ``/api/v1`` prefix: a display device only
needs the code from ``POST /pos/display/session``.

Protocol (all frames are JSON):
* server -> client on connect:
  ``{"type": "snapshot", "state", "data", "connected_clients", "updated_at"}``
* server -> client after every push:
  ``{"type": "update", "state", "data", "updated_at"}``
* server -> client every ``DISPLAY_HEARTBEAT_SECONDS``:
  ``{"type": "heartbeat", "ts"}``
* client -> server: ``ping`` / ``{"type": "ping"}`` produces a heartbeat.

The code is the only credential, so it is generated per tenant + cashier and
kept unguessable. Unknown/expired codes are closed with application code 4404.
"""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.display_service import (
    DisplayConnection,
    display_hub,
    heartbeat_message,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Customer Display"])

_PING_WORDS = ("ping", "heartbeat")


async def _pump(websocket: WebSocket, connection: DisplayConnection) -> None:
    """Send queued updates, with a heartbeat whenever the room is quiet."""
    while not connection.closed:
        try:
            message = await asyncio.wait_for(
                connection.queue.get(), timeout=display_hub.heartbeat_seconds
            )
        except asyncio.TimeoutError:
            message = heartbeat_message()
        if connection.closed:
            break
        await websocket.send_json(message)


async def _listen(websocket: WebSocket, connection: DisplayConnection) -> None:
    """Consume client frames; only ``ping`` has meaning today."""
    while True:
        message = await websocket.receive()
        if message.get("type") == "websocket.disconnect":
            # Normal completion; the handler's finally block detaches us.
            return
        raw = message.get("text")
        if not raw:
            continue
        if raw.strip().lower() in _PING_WORDS:
            connection.enqueue(heartbeat_message())
            continue
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("type") in _PING_WORDS:
            connection.enqueue(heartbeat_message())


@router.websocket("/ws/display/{code}")
async def display_socket(websocket: WebSocket, code: str) -> None:
    normalized = code.strip().upper()
    joined = display_hub.connect(normalized)
    if joined is None:
        # Accept before closing so the client gets an application close code
        # it can distinguish from a network failure.
        await websocket.accept()
        await websocket.close(code=4404, reason="Display session not found")
        return

    connection, snapshot = joined
    pump: asyncio.Task | None = None
    listen: asyncio.Task | None = None
    try:
        await websocket.accept()
        await websocket.send_json(snapshot)
        pump = asyncio.create_task(_pump(websocket, connection))
        listen = asyncio.create_task(_listen(websocket, connection))
        done, pending = await asyncio.wait(
            {pump, listen}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if task.cancelled():
                continue
            error = task.exception()
            if error is not None and not isinstance(error, WebSocketDisconnect):
                logger.warning("Display socket task failed: %s", error)
    except WebSocketDisconnect:
        pass
    finally:
        display_hub.disconnect(normalized, connection)
        for task in (pump, listen):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(
            *(task for task in (pump, listen) if task is not None),
            return_exceptions=True,
        )
        try:
            await websocket.close()
        except (RuntimeError, WebSocketDisconnect):
            # Already closed by the peer.
            pass
