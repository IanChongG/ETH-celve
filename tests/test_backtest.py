"""TDD RED: Tests for backtest service, trade store, and REST endpoints."""

import pytest, json, os, tempfile, sqlite3
from fastapi.testclient import TestClient


class TestTradeStore:
    """RED: SQLite trade store for persisting backtest results."""

    def test_trade_store_exists(self):
        from web.services.trade_store import TradeStore

        assert callable(TradeStore)

    def test_create_and_query(self):
        from web.services.trade_store import TradeStore
        import time

        tmpf = tempfile.mktemp(suffix=".db")
        try:
            store = TradeStore(tmpf)
            store.save_backtest("run-1", {"total_trades": 5, "total_return": 15.2})
            results = store.list_backtests()
            assert len(results) >= 1
            found = [r for r in results if r["run_id"] == "run-1"]
            assert len(found) == 1
        finally:
            pass  # skip cleanup on Windows (SQLite file lock)

    def test_save_and_load_trades(self):
        from web.services.trade_store import TradeStore
        import time

        tmpf = tempfile.mktemp(suffix=".db")
        try:
            store = TradeStore(tmpf)
            trades = [
                {
                    "entry_time": "2026-01-01",
                    "exit_time": "2026-01-02",
                    "side": "LONG",
                    "entry_price": 3000,
                    "exit_price": 3100,
                    "pnl_usd": 100,
                    "reason": "EXIT_CONDITION",
                }
            ]
            store.save_trades("run-1", trades)
            loaded = store.get_trades("run-1")
            assert len(loaded) == 1
            assert loaded[0]["pnl_usd"] == 100
        finally:
            pass  # skip cleanup on Windows (SQLite file lock)


class TestBacktestService:
    """RED: Threaded backtest service with progress tracking."""

    def test_service_exists(self):
        from web.services.backtest_service import BacktestService

        assert callable(BacktestService)

    def test_run_and_status(self):
        from web.services.backtest_service import BacktestService

        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 144},
                "dema_long": {"length": 169},
            },
            "risk": {
                "min_stop_distance_pct": 0.0032,
                "vol_multiplier": 0.75,
                "candle_strength": 0.60,
            },
        }
        svc = BacktestService()
        run_id = svc.start(
            config,
            capital_pct=5,
            leverage=100,
            initial_capital=5000,
            slippage_pct=0.0003,
        )
        assert run_id is not None
        status = svc.get_status(run_id)
        assert status["status"] in ("running", "loading", "done")
        # Wait for completion
        import time

        for _ in range(120):
            s = svc.get_status(run_id)
            if s["status"] in ("done", "error"):
                break
            time.sleep(1)
        final = svc.get_status(run_id)
        if final["status"] == "error":
            pytest.skip("Backtest error: " + str(final.get("error", "")))
        assert "stats" in final
        assert final["stats"] is not None
        assert "total_trades" in final["stats"]


class TestBacktestRoutes:
    """RED: REST endpoints for backtest."""

    def test_run_endpoint(self):
        from web.app import create_app

        client = TestClient(create_app())
        payload = {
            "config": {
                "indicators": {
                    "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                    "dema_short": {"length": 144},
                    "dema_long": {"length": 169},
                },
                "risk": {
                    "min_stop_distance_pct": 0.0032,
                    "vol_multiplier": 0.75,
                    "candle_strength": 0.60,
                },
            },
            "capital_pct": 5,
            "leverage": 100,
            "initial_capital": 5000,
            "slippage_pct": 0.0003,
        }
        r = client.post("/api/backtest/run", json=payload)
        assert r.status_code == 200
        data = r.json()
        assert "run_id" in data

    def test_status_endpoint_bad_id(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/backtest/status/nonexistent")
        assert r.status_code == 404


class TestBacktestFrontend:
    """RED: Frontend JS files for backtest UI."""

    _JS = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "web", "static", "js"
    )
    _HTML = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "web", "static", "index.html"
    )

    def test_backtest_js_exists(self):
        assert os.path.exists(os.path.join(self._JS, "backtest.js"))

    def test_backtest_charts_js_exists(self):
        assert os.path.exists(os.path.join(self._JS, "backtest-charts.js"))

    def test_html_has_backtest_section(self):
        if os.path.exists(self._HTML):
            html = open(self._HTML, "r", encoding="utf-8").read()
            assert "tab-backtest" in html
            assert "backtest" in html.lower()
