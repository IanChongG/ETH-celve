"""REST routes for bot lifecycle: start, stop, status."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from web.app import get_bot_service

router = APIRouter(tags=["bot"])


class StartRequest(BaseModel):
    dry_run: bool = True


class MessageResponse(BaseModel):
    ok: bool
    message: str


@router.get("/bot/status")
async def bot_status():
    """Return current bot state."""
    svc = get_bot_service()
    return svc.get_status()


@router.post("/bot/start", response_model=MessageResponse)
async def bot_start(req: StartRequest):
    """Start the trading bot. Returns 409 if already running."""
    svc = get_bot_service()
    if svc.is_running():
        raise HTTPException(status_code=409, detail="Bot is already running")
    svc.start(dry_run=req.dry_run)
    mode = "dry-run" if req.dry_run else "live"
    return MessageResponse(ok=True, message=f"Bot started ({mode})")


@router.post("/bot/stop", response_model=MessageResponse)
async def bot_stop():
    """Stop the trading bot."""
    svc = get_bot_service()
    svc.stop()
    return MessageResponse(ok=True, message="Bot stopped")
