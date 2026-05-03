"""FastAPI application factory for the trading bot web interface."""

import yaml
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from web.services.bot_service import BotService

# Project root (parent of web/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_PATH = _PROJECT_ROOT / "config" / "settings.yaml"
_static_dir = Path(__file__).resolve().parent / "static"

# Singletons — one per process
_bot_service: BotService | None = None
_config: dict | None = None


def _load_config() -> dict:
    """Load settings.yaml into memory. Returns defaults if file missing."""
    global _config
    if _config is not None:
        return _config
    if _CONFIG_PATH.exists():
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            _config = yaml.safe_load(f) or {}
    else:
        _config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
    return _config


def get_bot_service() -> BotService:
    """Return the shared BotService singleton."""
    global _bot_service
    if _bot_service is None:
        _bot_service = BotService(_load_config())
    return _bot_service


def create_app() -> FastAPI:
    """Build and return the FastAPI application."""
    # Ensure config is loaded early
    _load_config()

    app = FastAPI(title="ETH Trading Bot", version="1.0.0")

    # CORS — allow all origins for local use
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    from web.api.routes_bot import router as bot_router
    from web.api.routes_config import router as config_router
    from web.api.routes_data import router as data_router
    from web.api.routes_backtest import router as backtest_router
    from web.api.routes_optimize import router as optimize_router
    from web.api.ws_bot import router as ws_router

    app.include_router(bot_router, prefix="/api")
    app.include_router(config_router, prefix="/api")
    app.include_router(data_router, prefix="/api")
    app.include_router(backtest_router, prefix="/api")
    app.include_router(optimize_router, prefix="/api")
    app.include_router(ws_router)

    # Serve static files
    if _static_dir.exists():
        app.mount(
            "/", StaticFiles(directory=str(_static_dir), html=True), name="static"
        )

    return app
