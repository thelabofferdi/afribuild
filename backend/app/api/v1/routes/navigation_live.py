from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.core.deps import resolve_user_from_token
from app.db.session import AsyncSessionLocal
from app.services.spatial_context_service import get_live_navigation_delta

router = APIRouter(prefix="/navigation/live", tags=["navigation-live"])


def _extract_ws_token(websocket: WebSocket) -> str | None:
    token = websocket.query_params.get("token")
    if token:
        return token

    auth_header = websocket.headers.get("authorization")
    if not auth_header:
        return None
    scheme, _, raw_token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not raw_token:
        return None
    return raw_token


@router.websocket("/{session_id}")
async def navigation_live_ws(
    websocket: WebSocket,
    session_id: uuid.UUID,
    lookahead: int = Query(3, ge=1, le=8),
):
    token = _extract_ws_token(websocket)
    if not token:
        await websocket.close(code=4401)
        return

    try:
        async with AsyncSessionLocal() as db:
            user = await resolve_user_from_token(db, token)
    except Exception:
        await websocket.close(code=4401)
        return

    if not user or not user.is_active:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    try:
        while True:
            payload: dict
            try:
                async with AsyncSessionLocal() as db:
                    payload = await get_live_navigation_delta(
                        db,
                        user_id=user.id,
                        session_id=session_id,
                        lookahead=lookahead,
                    )
            except WebSocketDisconnect:
                break
            except Exception:
                payload = {
                    "type": "navigation_context",
                    "session_id": str(session_id),
                    "error": "live_context_unavailable",
                }

            try:
                await websocket.send_json(payload)
            except (RuntimeError, WebSocketDisconnect):
                break
            await asyncio.sleep(float(settings.SPATIAL_CONTEXT_LIVE_WS_POLL_SECONDS))
    except WebSocketDisconnect:
        return
