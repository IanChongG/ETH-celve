"""REST routes for configuration management."""

import yaml
from pathlib import Path
from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_CONFIG_PATH = _PROJECT_ROOT / "config" / "settings.yaml"

router = APIRouter(tags=["config"])


@router.get("/config")
async def get_config():
    """Return the full settings.yaml as JSON."""
    if not _CONFIG_PATH.exists():
        return {"error": "Config file not available"}
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class ConfigUpdate(BaseModel):
    exchange: Optional[dict] = None
    indicators: Optional[dict] = None
    risk: Optional[dict] = None
    runner: Optional[dict] = None
    logging: Optional[dict] = None
    model_config = {"extra": "forbid"}


@router.put("/config")
async def put_config(payload: ConfigUpdate):
    """Update settings.yaml. Only writes top-level keys present in payload."""
    current = {}
    if _CONFIG_PATH.exists():
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            current = yaml.safe_load(f) or {}
    current.update(payload.model_dump(exclude_none=True))
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(current, f, allow_unicode=True, default_flow_style=False)
    # Invalidate memory cache
    import web.app

    web.app._config = None
    return current
