"""WebSocket endpoint for real-time bot event streaming."""

import asyncio
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from web.app import get_bot_service

router = APIRouter()
_log = logging.getLogger("web.ws")


@router.websocket("/ws")
async def websocket_bot(websocket: WebSocket):
    await websocket.accept()
    svc = get_bot_service()
    last_running = None
    try:
        while True:
            events = svc.get_events()
            for event in events:
                try:
                    await websocket.send_json(event)
                except Exception as e:
                    _log.warning("WS send: %s", e)
                    return
            current = svc.is_running()
            if current != last_running:
                await websocket.send_json(
                    {"type": "status", "data": {"running": current, "dry_run": svc._dry_run}}
                )
                last_running = current
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        _log.warning("WS: %s", e)
