"""Threaded backtest runner with progress tracking for web API."""

import threading
import uuid
import sys
import os

# Ensure backtest.py is importable
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


def _sanitize_stats(stats: dict) -> dict:
    """Convert non-serializable values to native types."""
    import pandas as pd

    out = {}
    for k, v in stats.items():
        if isinstance(v, pd.Series):
            out[k] = {str(ki): float(vi) for ki, vi in v.items()}
        elif hasattr(v, "item"):
            out[k] = float(v)
        else:
            out[k] = v
    return out


class BacktestService:
    """Runs backtest in thread, tracks progress via status dict."""

    def __init__(self):
        self._runs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(
        self,
        config: dict,
        capital_pct: float = 5.0,
        leverage: int = 100,
        initial_capital: float = 5000.0,
        slippage_pct: float = 0.0003,
    ) -> str:
        run_id = uuid.uuid4().hex[:12]
        status = {"status": "loading", "progress": 0, "stats": None, "error": None}

        with self._lock:
            self._runs[run_id] = status

        thread = threading.Thread(
            target=self._run_backtest,
            args=(run_id, config, capital_pct, leverage, initial_capital, slippage_pct),
            daemon=True,
        )
        thread.start()
        return run_id

    def get_status(self, run_id: str) -> dict:
        with self._lock:
            return self._runs.get(
                run_id,
                {
                    "status": "not_found",
                    "progress": 0,
                    "stats": None,
                    "error": "Unknown run_id",
                },
            )

    def _run_backtest(
        self,
        run_id: str,
        config: dict,
        capital_pct: float,
        leverage: int,
        initial_capital: float,
        slippage_pct: float,
    ):
        try:
            from backtest import fetch_or_load_candles, run_backtest

            def progress_cb(current: int, total: int):
                pct = min(99, int(current / max(total, 1) * 100))
                with self._lock:
                    if run_id in self._runs:
                        self._runs[run_id]["progress"] = pct
                        self._runs[run_id]["status"] = "running"

            # Load data
            days = 365
            df = fetch_or_load_candles(days)

            # Run backtest
            result = run_backtest(
                df,
                config,
                capital_pct=capital_pct,
                leverage=leverage,
                initial_capital=initial_capital,
                slippage_pct=slippage_pct,
                silent=True,
                progress_cb=progress_cb,
            )

            stats = result.get("stats", {})
            # Convert pandas objects to JSON-serializable types
            stats = _sanitize_stats(stats)
            equity = result.get("equity")
            if equity is not None and hasattr(equity, "to_dict"):
                stats["equity"] = [
                    {"time": str(k), "value": float(v)}
                    for k, v in equity.to_dict().items()
                ]
            trades = result.get("trades", [])

            # Save to trade store
            from web.services.trade_store import TradeStore

            store = TradeStore()
            store.save_backtest(run_id, stats, config)
            if trades:
                store.save_trades(run_id, trades)

            with self._lock:
                self._runs[run_id] = {
                    "status": "done",
                    "progress": 100,
                    "stats": stats,
                    "trades": trades,
                    "error": None,
                }

        except Exception as e:
            with self._lock:
                self._runs[run_id] = {
                    "status": "error",
                    "progress": 0,
                    "stats": None,
                    "error": str(e),
                }
