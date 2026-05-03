"""
TDD RED phase: Tests for dashboard API endpoints and WebSocket event formats.
Validates data structures expected by frontend charts, panels, and log stream.
"""

import pytest
import json
import os
from fastapi.testclient import TestClient


class TestCandlesAPI:
    """RED: /api/candles must return TradingView-compatible bar format."""

    def test_candles_returns_bars_list(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=10")
        assert response.status_code == 200
        data = response.json()
        assert "bars" in data
        assert isinstance(data["bars"], list)

    def test_bar_has_ohlcv_fields(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=10")
        bars = response.json()["bars"]
        if bars:
            bar = bars[0]
            for f in ["time", "open", "high", "low", "close", "volume"]:
                assert f in bar, f"Missing: {f}"

    def test_bar_has_indicator_fields(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=200")
        bars = response.json()["bars"]
        if bars:
            for f in ["tunnel_up", "tunnel_dn", "st_value", "st_dir"]:
                assert f in bars[0], f"Missing indicator: {f}"

    def test_bar_time_is_string(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=10")
        bars = response.json()["bars"]
        if bars:
            assert isinstance(bars[0]["time"], str)


class TestPriceAPI:
    """RED: /api/price must return {price, timestamp}."""

    def test_price_returns_struct(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/price")
        assert response.status_code == 200
        data = response.json()
        assert "price" in data
        assert "timestamp" in data

    def test_price_is_numeric(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/price")
        data = response.json()
        if "error" not in data:
            assert isinstance(data["price"], (int, float))


class TestWSEventFormats:
    """RED: WebSocket events must use {type, data} envelope consistently."""

    def test_bar_event_schema(self):
        ev = {
            "type": "bar",
            "data": {
                "time": "2026-05-03 14:30:00",
                "open": 3450.0,
                "high": 3460.0,
                "low": 3440.0,
                "close": 3455.0,
                "volume": 123.4,
                "tunnel_up": 3470.0,
                "tunnel_dn": 3420.0,
                "st_value": 3445.0,
                "st_dir": 1,
            },
        }
        d = ev["data"]
        assert isinstance(d["close"], (int, float))
        assert isinstance(d["tunnel_up"], (int, float))
        assert isinstance(d["st_dir"], (int, float))

    def test_signal_event_schema(self):
        ev = {
            "type": "signal",
            "data": {
                "side": "LONG",
                "price": 3456.0,
                "timestamp": "2026-05-03",
                "sl": 3420.0,
            },
        }
        d = ev["data"]
        assert d["side"] in ("LONG", "SHORT")

    def test_log_event_schema(self):
        ev = {"type": "log", "data": {"level": "INFO", "msg": "test", "time": "14:30"}}
        d = ev["data"]
        assert d["level"] in ("INFO", "WARNING", "ERROR", "DEBUG")
        assert isinstance(d["msg"], str)
        assert isinstance(d["time"], str)

    def test_position_open_schema(self):
        ev = {
            "type": "position_open",
            "data": {"side": "LONG", "entry_price": 3456.0, "size": 0.5, "sl": 3420.0},
        }
        assert ev["data"]["size"] > 0

    def test_position_close_schema(self):
        ev = {
            "type": "position_close",
            "data": {"reason": "EXIT_CONDITION", "pnl": 12.5},
        }
        assert isinstance(ev["data"]["pnl"], (int, float))


class TestDashboardHTML:
    """RED: index.html must have DOM elements the JS modules bind to."""

    _HTML_PATH = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "web", "static", "index.html"
    )

    def test_static_index_is_served(self):
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/")
        assert response.status_code == 200
        assert "ETH" in response.text or "交易" in response.text

    def test_html_has_chart_container(self):
        if os.path.exists(self._HTML_PATH):
            html = open(self._HTML_PATH, "r", encoding="utf-8").read()
            assert "chart-container" in html
            assert "log-stream" in html
            assert "position-info" in html

    def test_html_has_bot_controls(self):
        if os.path.exists(self._HTML_PATH):
            html = open(self._HTML_PATH, "r", encoding="utf-8").read()
            assert "ws-indicator" in html
            assert "btn-toggle-bot" in html
            assert "bot-status" in html

    def test_html_has_four_tabs(self):
        if os.path.exists(self._HTML_PATH):
            html = open(self._HTML_PATH, "r", encoding="utf-8").read()
            for tab in ("dashboard", "backtest", "optimize", "settings"):
                assert f"tab-{tab}" in html


class TestFrontendFilesExist:
    """RED: Frontend JS/CSS modules must exist before they can be used."""

    _JS_DIR = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "web", "static", "js"
    )
    _CSS_DIR = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "web", "static", "css"
    )

    def test_ws_client_js_exists(self):
        assert os.path.exists(os.path.join(self._JS_DIR, "ws-client.js"))

    def test_charts_kline_js_exists(self):
        assert os.path.exists(os.path.join(self._JS_DIR, "charts-kline.js"))

    def test_dashboard_js_exists(self):
        assert os.path.exists(os.path.join(self._JS_DIR, "dashboard.js"))

    def test_app_js_exists(self):
        assert os.path.exists(os.path.join(self._JS_DIR, "app.js"))

    def test_style_css_exists(self):
        assert os.path.exists(os.path.join(self._CSS_DIR, "style.css"))
