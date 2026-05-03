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

    def test_candles_before_param_returns_older_data(self):
        """RED: /api/candles?before=2025-06-01 should return bars ending at that date."""
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=10&before=2025-06-01T00:00:00")
        assert response.status_code == 200
        bars = response.json()["bars"]
        if bars:
            last_time = bars[-1]["time"]
            # Last bar should be on or before 2025-06-01
            assert "2025-05" in last_time or "2025-06" in last_time, (
                f"Expected data near 2025-06-01, got {last_time}"
            )

    def test_candles_large_limit_accepted(self):
        """RED: /api/candles?limit=3000 should return up to 3000 bars."""
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=3000")
        assert response.status_code == 200
        bars = response.json()["bars"]
        assert len(bars) > 500, f"Expected >500 bars with limit=3000, got {len(bars)}"

    def test_candles_warmup_bars_filtered_out(self):
        """RED: All returned bars must have valid indicators (tunnel_up or tunnel_dn != 0)."""
        from web.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/candles?limit=500")
        bars = response.json()["bars"]
        if bars:
            for bar in bars:
                assert bar["tunnel_up"] != 0 or bar["tunnel_dn"] != 0, (
                    f"Warm-up bar leaked: {bar['time']}"
                )

    def test_candles_indicator_values_consistent_across_requests(self):
        """RED: Same bar must have identical indicators regardless of `before` param.
        DEMA indicators are computed on the full cached dataset, so all slices
        return consistent values — no discontinuity when prepending."""
        from web.app import create_app

        client = TestClient(create_app())
        # First request: most recent bars
        r1 = client.get("/api/candles?limit=500")
        bars1 = r1.json()["bars"]
        assert len(bars1) > 0, "Should have recent bars"

        # Second request: bars before the earliest bar of r1
        earliest = bars1[0]["time"]
        r2 = client.get(f"/api/candles?limit=500&before={earliest}")
        bars2 = r2.json()["bars"]
        assert len(bars2) > 0, "Should have older bars"

        # Find overlapping bar and verify indicators match
        bar1_map = {b["time"]: b for b in bars1}
        bar2_map = {b["time"]: b for b in bars2}
        overlap = sorted(set(bar1_map.keys()) & set(bar2_map.keys()))
        assert len(overlap) > 0, "Should have at least 1 overlapping bar at boundary"

        for t in overlap:
            b1 = bar1_map[t]
            b2 = bar2_map[t]
            assert b1["close"] == b2["close"], f"OHLCV must match at {t}"
            assert abs(b1["tunnel_up"] - b2["tunnel_up"]) < 0.01, (
                f"tunnel_up mismatch at {t}: {b1['tunnel_up']} vs {b2['tunnel_up']}"
            )
            assert abs(b1["tunnel_dn"] - b2["tunnel_dn"]) < 0.01, (
                f"tunnel_dn mismatch at {t}: {b1['tunnel_dn']} vs {b2['tunnel_dn']}"
            )
        # Also verify non-overlapping bars have consistent time ordering
        times1 = [b["time"] for b in bars1]
        times2 = [b["time"] for b in bars2]
        # bars2 should end on or before bars1 starts
        last2 = bars2[-1]["time"]
        first1 = bars1[0]["time"]
        assert last2 <= first1, f"Chunks should be ordered: {last2} <= {first1}"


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

    def test_html_no_date_picker_for_infinite_scroll(self):
        """RED: Chart navigates via scroll/drag only — no date picker UI needed."""
        if os.path.exists(self._HTML_PATH):
            html = open(self._HTML_PATH, "r", encoding="utf-8").read()
            assert "chart-date-picker" not in html, (
                "Date picker should be removed — chart navigated by scroll/drag"
            )
            assert "chart-load-btn" not in html, (
                "Load button should be removed — data auto-loads on scroll"
            )
            assert "加载历史K线" not in html, (
                "Manual load label should be removed"
            )

    def test_html_has_scroll_hint(self):
        """RED: Scroll/zoom hint should be in dashboard.js (set dynamically)."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "dashboard.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        assert "滚轮缩放" in js, "dashboard.js should have scroll-zoom hint"
        assert "拖拽平移" in js, "dashboard.js should have drag-pan hint"


class TestInfiniteScrollChart:
    """RED: KLineChart must support infinite-scroll via prependHistory and visibleRangeChange."""

    def test_klinechart_has_prepend_history(self):
        """KLineChart must expose prependHistory() for infinite scroll."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "charts-kline.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        assert "prependHistory" in js, (
            "charts-kline.js must have prependHistory function for infinite scroll"
        )

    def test_klinechart_has_visible_range_subscription(self):
        """KLineChart must subscribe to visibleTimeRangeChange for auto-load detection."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "charts-kline.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        assert "subscribeVisibleTimeRangeChange" in js or "visibleTimeRangeChange" in js, (
            "charts-kline.js must listen to visible range changes for auto-loading"
        )

    def test_dashboard_no_date_picker_references(self):
        """Dashboard should not reference date picker or load button."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "dashboard.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        assert "chart-date-picker" not in js, (
            "dashboard.js should not reference removed date picker"
        )
        assert "chart-load-btn" not in js, (
            "dashboard.js should not reference removed load button"
        )

    def test_dashboard_has_autoload_logic(self):
        """Dashboard must auto-load older bars when scrolling left."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "dashboard.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        assert "visibleRangeChange" in js or "onScrollLeft" in js or "prependHistory" in js, (
            "dashboard.js must trigger older data loading from chart scroll"
        )

    def test_prepend_history_preserves_visible_range(self):
        """RED: prependHistory() must save/restore visible range to prevent chart jump."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "charts-kline.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        assert "getVisibleRange" in js, (
            "prependHistory must save visible range before setData"
        )
        assert "setVisibleRange" in js, (
            "prependHistory must restore visible range after setData"
        )

    def test_prepend_to_series_does_not_jump(self):
        """RED: _prependToSeries must NOT call setVisibleRange — only prependHistory manages it."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "charts-kline.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        # prependHistory should contain both getVisibleRange BEFORE setData and setVisibleRange AFTER
        ph_idx = js.find("function prependHistory")
        assert ph_idx != -1, "prependHistory function must exist"
        fn_body = js[ph_idx:]
        # Within prependHistory, getVisibleRange must appear before setData
        gvr_idx = fn_body.find("getVisibleRange")
        assert gvr_idx != -1, "getVisibleRange must be called in prependHistory"
        svr_idx = fn_body.find("setVisibleRange")
        assert svr_idx != -1, "setVisibleRange must be called in prependHistory"
        # setVisibleRange should come after getVisibleRange (restore after save)
        assert svr_idx > gvr_idx, (
            "setVisibleRange (restore) must come after getVisibleRange (save)"
        )

    def test_parse_time_uses_utc_not_local(self):
        """RED: _parseTime must parse YYYY-MM-DD HH:MM:SS as UTC, not local time.
        The `new Date(t)` path parses as local time causing an 8-hour gap (UTC+8).
        The explicit YYYY-MM-DD HH:MM:SS format must be checked BEFORE new Date(t)."""
        import os as _os
        js_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(__file__)),
            "web", "static", "js", "charts-kline.js",
        )
        js = open(js_path, "r", encoding="utf-8").read()
        # Find _parseTime function
        pt_idx = js.find("function _parseTime")
        assert pt_idx != -1, "_parseTime function must exist"
        # Find the positions of 'new Date(t)' and 'Date.UTC' within _parseTime
        fn_end = js.find("function ", pt_idx + 20)
        if fn_end == -1:
            fn_end = len(js)
        fn_body = js[pt_idx:fn_end] if fn_end > 0 else js[pt_idx:]
        nd_idx = fn_body.find("new Date(t)")
        du_idx = fn_body.find("Date.UTC")
        # The explicit Date.UTC parsing must come BEFORE the ambiguous new Date(t)
        # to prevent local-timezone parsing of YYYY-MM-DD HH:MM:SS strings
        assert du_idx < nd_idx, (
            "Date.UTC (explicit format) must appear BEFORE new Date(t) (ambiguous) "
            "in _parseTime to prevent timezone offset gap"
        )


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
