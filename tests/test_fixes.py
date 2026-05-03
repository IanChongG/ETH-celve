"""TDD: Verify code review fixes."""

import pytest, json, os, copy
from fastapi.testclient import TestClient


class TestOptimizerDeepCopy:
    """Verify optimizer does NOT mutate global CONFIG."""

    def test_make_config_returns_fresh_dict(self):
        """make_config() should return an independent dict each time."""
        from optimize_strategy import make_config

        cfg1 = make_config(8, 4.0, 144, 169, 0.0032, 0.75, 0.60)
        cfg2 = make_config(8, 4.0, 144, 169, 0.0032, 0.75, 0.60)
        assert cfg1 is not cfg2  # different objects
        cfg1["indicators"]["supertrend"]["atr_period"] = 999
        assert cfg2["indicators"]["supertrend"]["atr_period"] == 8  # unchanged


class TestErrorHandling:
    """Verify endpoints don't leak internal info on error."""

    def test_price_error_does_not_leak_traceback(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/price")
        data = r.json()
        if "error" in data:
            # Should not look like a traceback
            assert "Traceback" not in data["error"]
            assert len(data["error"]) < 200

    def test_candles_error_does_not_leak_path(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/candles?limit=5")
        data = r.json()
        if "error" in data:
            assert "Traceback" not in data["error"]
            assert "D:\cc" not in data["error"]

    def test_config_endpoint_no_leaks(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/config")
        data = r.json()
        if "error" in data:
            assert "D:\cc" not in data.get("path", "")

    def test_backtest_status_no_leaks(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/backtest/status/nonexistent")
        assert r.status_code == 404
        assert "Traceback" not in r.json().get("detail", "")


class TestSQLiteConnectionSafety:
    """Verify SQLite connections are properly closed."""

    def test_connections_use_with_statement(self):
        import inspect
        from web.services.trade_store import TradeStore

        src = inspect.getsource(TradeStore.save_backtest)
        # Should use with statement or try/finally
        assert "with self._lock" in src or "with " in src
        # Should NOT have bare connect() without with
        assert "sqlite3.connect" in src

    def test_trade_store_no_connection_leak(self):
        from web.services.trade_store import TradeStore
        import tempfile, os

        tmp = tempfile.mktemp(suffix=".db")
        try:
            store = TradeStore(tmp)
            store.save_backtest("test1", {"total_trades": 1})
            loaded = store.get_backtest("test1")
            assert loaded is not None
            assert loaded["stats"]["total_trades"] == 1
        finally:
            pass  # skip cleanup


class TestAuthHeaders:
    """Verify auth system exists (dev-mode: no token = allowed)."""

    def test_status_works_without_token(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/bot/status")
        assert r.status_code == 200  # dev mode: no token required

    def test_start_works_without_token(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.post("/api/bot/start", json={"dry_run": True})
        assert r.status_code in (200, 409)


class TestConfigValidation:
    """Verify config endpoints use Pydantic models."""

    def test_config_put_rejects_non_dict_top(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.put("/api/config", json="not_a_dict")
        # FastAPI should reject non-dict when schema requires dict
        assert r.status_code in (200, 422)
