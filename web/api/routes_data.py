"""REST routes for market data and trade history."""

import time as _time
import pandas as pd
from datetime import datetime
from fastapi import APIRouter, Query

from bot.exchange import ExchangeClient
from bot.indicators import compute_all_indicators
from web.app import _load_config

router = APIRouter(tags=["data"])

# ── Full-dataset indicator cache ──────────────────────────────────────
# DEMA indicators depend on ALL prior data, so computing on different
# window sizes produces different values for the same bar.  We cache the
# full computed dataframe so every API slice returns consistent numbers,
# eliminating visual discontinuities when the frontend prepends older bars.
_CACHED_DF: pd.DataFrame | None = None
_CACHE_TS: float = 0.0
_CACHE_TTL: float = 300.0  # seconds — refresh to include new live candles


def _get_indicator_cache() -> pd.DataFrame:
    """Return the full dataset with indicators computed. Builds once, refreshes
    every _CACHE_TTL seconds so live data trickles in."""
    global _CACHED_DF, _CACHE_TS
    now = _time.time()
    if _CACHED_DF is not None and (now - _CACHE_TS) < _CACHE_TTL:
        return _CACHED_DF.copy()

    config = _load_config()
    exchange = ExchangeClient(config)
    df = exchange.fetch_ohlcv(limit=40000)  # full seed + live
    df = compute_all_indicators(df, config)
    _CACHED_DF = df.copy()
    _CACHE_TS = now
    return df


@router.get("/candles")
async def get_candles(
    limit: int = Query(default=200, le=3000),
    before: str | None = Query(default=None, description="ISO timestamp to load bars before"),
):
    """Return recent OHLCV candles with indicator values.

    All slices come from a single cached computation of the full dataset,
    so indicator values are always consistent — no visual break when the
    frontend prepends older chunks via infinite-scroll.

    Set `before` to an ISO timestamp (e.g. 2026-04-01T00:00:00) to load
    bars up to that point, enabling historical navigation.
    """
    try:
        df = _get_indicator_cache()

        # If `before` is given, slice data up to that timestamp
        if before:
            try:
                cutoff = pd.Timestamp(before)
                df = df[df.index <= cutoff]
            except Exception:
                pass  # invalid before → return all

        bars: list[dict] = []
        for idx in range(len(df)):
            row = df.iloc[idx]
            st_cols = [c for c in df.columns if c.startswith("SUPERTd_")]
            st_dir = (
                int(row[st_cols[0]]) if st_cols and not pd.isna(row[st_cols[0]]) else 0
            )
            st_val_col = st_cols[0].replace("SUPERTd_", "SUPERT_") if st_cols else ""
            tunnel_up = (
                float(row.get("tunnel_up", 0))
                if not pd.isna(row.get("tunnel_up", 0))
                else 0.0
            )
            tunnel_dn = (
                float(row.get("tunnel_dn", 0))
                if not pd.isna(row.get("tunnel_dn", 0))
                else 0.0
            )
            st_value = (
                float(row[st_val_col])
                if st_val_col and st_val_col in row.index and not pd.isna(row[st_val_col])
                else 0.0
            )
            # Skip warm-up bars (no valid indicators yet)
            if tunnel_up == 0.0 and tunnel_dn == 0.0:
                continue
            bars.append(
                {
                    "time": str(row.name),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row.get("volume", 0)),
                    "tunnel_up": tunnel_up,
                    "tunnel_dn": tunnel_dn,
                    "st_value": st_value,
                    "st_dir": st_dir,
                }
            )
        # Return requested number of bars
        if len(bars) > limit:
            bars = bars[-limit:]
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
