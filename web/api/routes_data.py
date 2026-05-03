"""REST routes for market data and trade history."""

import os
import pandas as pd
from datetime import datetime
from fastapi import APIRouter, Query

from bot.exchange import ExchangeClient
from bot.indicators import compute_all_indicators
from web.app import _load_config

router = APIRouter(tags=["data"])

_CACHE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "data",
    "eth_15m_seed.csv",
)


@router.get("/candles")
async def get_candles(limit: int = Query(default=200, le=500)):
    """Return recent OHLCV candles with indicator values."""
    config = _load_config()
    try:
        exchange = ExchangeClient(config)
        df = exchange.fetch_ohlcv(limit=limit)
        df = compute_all_indicators(df, config)

        bars = []
        for idx in range(len(df)):
            row = df.iloc[idx]
            st_cols = [c for c in df.columns if c.startswith("SUPERTd_")]
            st_dir = (
                int(row[st_cols[0]]) if st_cols and not pd.isna(row[st_cols[0]]) else 0
            )
            st_val_col = st_cols[0].replace("SUPERTd_", "SUPERT_") if st_cols else ""
            bars.append(
                {
                    "time": str(row.name),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row.get("volume", 0)),
                    "tunnel_up": float(row.get("tunnel_up", 0))
                    if not pd.isna(row.get("tunnel_up", 0))
                    else 0,
                    "tunnel_dn": float(row.get("tunnel_dn", 0))
                    if not pd.isna(row.get("tunnel_dn", 0))
                    else 0,
                    "st_value": float(row[st_val_col])
                    if st_val_col
                    and st_val_col in row.index
                    and not pd.isna(row[st_val_col])
                    else 0,
                    "st_dir": st_dir,
                }
            )
        return {"bars": bars}
    except Exception:
        return {"bars": [], "error": "Failed to fetch market data"}


@router.get("/price")
async def get_price():
    """Return current ticker price."""
    config = _load_config()
    try:
        exchange = ExchangeClient(config)
        price = exchange.fetch_ticker_price()
        return {"price": price, "timestamp": datetime.now().isoformat()}
    except Exception:
        return {
            "price": 0,
            "timestamp": datetime.now().isoformat(),
            "error": "Price unavailable",
        }


@router.get("/trades")
async def get_trades(limit: int = Query(default=50, le=200)):
    """Return recent trade history (stub - will use SQLite later)."""
    return {"trades": []}
