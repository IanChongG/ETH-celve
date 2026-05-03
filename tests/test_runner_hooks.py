"""
TDD RED phase: Tests for event hook system in BotRunner.
These tests FAIL until event hooks are implemented in bot/runner.py.
"""

import pytest
import time
import threading
from unittest.mock import MagicMock, patch

# Reuse FakeExchange and FakeState from test_executor
from tests.test_executor import FakeExchange, FakeState


class TestBotRunnerHooks:
    """RED: BotRunner should support event hooks for WebSocket integration."""

    def test_runner_has_set_event_hooks_method(self):
        """BotRunner must expose set_event_hooks() method."""
        from bot.runner import BotRunner

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("bot.runner.ExchangeClient", return_value=FakeExchange()),
            patch("bot.runner.BotState", return_value=FakeState()),
        ):
            runner = BotRunner(config, dry_run=True)
            assert hasattr(runner, "set_event_hooks"), (
                "BotRunner should have set_event_hooks method"
            )
            assert callable(runner.set_event_hooks), (
                "set_event_hooks should be callable"
            )

    def test_set_event_hooks_accepts_named_hooks(self):
        """set_event_hooks() should accept on_bar, on_signal, etc."""
        from bot.runner import BotRunner

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        on_bar = MagicMock()
        on_signal = MagicMock()
        with (
            patch("bot.runner.ExchangeClient", return_value=FakeExchange()),
            patch("bot.runner.BotState", return_value=FakeState()),
        ):
            runner = BotRunner(config, dry_run=True)
            runner.set_event_hooks(
                on_bar=on_bar,
                on_signal=on_signal,
                on_position_open=MagicMock(),
                on_position_close=MagicMock(),
                on_log=MagicMock(),
            )
            # Should not raise

    def test_hooks_not_called_when_none(self):
        """When no hooks are set, calling _emit should not crash."""
        from bot.runner import BotRunner

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("bot.runner.ExchangeClient", return_value=FakeExchange()),
            patch("bot.runner.BotState", return_value=FakeState()),
        ):
            runner = BotRunner(config, dry_run=True)
            # _emit should not crash even without hooks
            if hasattr(runner, "_emit"):
                runner._emit("bar", {"test": True})

    def test_hook_exception_does_not_crash_emit(self):
        """If a hook callback raises, _emit should catch and continue."""
        from bot.runner import BotRunner

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        bad_hook = MagicMock(side_effect=RuntimeError("Boom"))
        with (
            patch("bot.runner.ExchangeClient", return_value=FakeExchange()),
            patch("bot.runner.BotState", return_value=FakeState()),
        ):
            runner = BotRunner(config, dry_run=True)
            runner.set_event_hooks(on_bar=bad_hook)
            # Should not raise — _emit looks up hook by event_type name
            if hasattr(runner, "_emit"):
                runner._emit("on_bar", {"test": True})
            # bad_hook should have been called
            bad_hook.assert_called_once()

    def test_original_run_method_still_works_without_hooks(self):
        """BotRunner.run() should still work when no hooks are set (backward compat)."""
        from bot.runner import BotRunner

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("bot.runner.ExchangeClient", return_value=FakeExchange()),
            patch("bot.runner.BotState", return_value=FakeState()),
        ):
            runner = BotRunner(config, dry_run=True)
            # Verify it initializes without error
            assert runner.executor.dry_run is True
            assert runner._shutdown_requested is False


class TestBotService:
    """RED: BotService wrapper for running bot in thread with event queue."""

    def test_bot_service_creation(self):
        """BotService should be creatable with a config dict."""
        from web.services.bot_service import BotService

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("web.services.bot_service.BotRunner"),
            patch("bot.runner.ExchangeClient"),
        ):
            svc = BotService(config)
            assert svc.is_running() is False

    def test_bot_service_start_stop(self):
        """BotService should start and stop the bot thread."""
        from web.services.bot_service import BotService

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("web.services.bot_service.BotRunner"),
            patch("bot.runner.ExchangeClient"),
        ):
            svc = BotService(config)
            assert svc.is_running() is False
            svc.start(dry_run=True)
            assert svc.is_running() is True
            svc.stop()
            assert svc.is_running() is False

    def test_bot_service_get_events_returns_list(self):
        """BotService.get_events() should return a list (possibly empty)."""
        from web.services.bot_service import BotService

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("web.services.bot_service.BotRunner"),
            patch("bot.runner.ExchangeClient"),
        ):
            svc = BotService(config)
            events = svc.get_events()
            assert isinstance(events, list)

    def test_bot_service_push_event_appears_in_get_events(self):
        """Events pushed via _push_event should appear in get_events()."""
        from web.services.bot_service import BotService

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("web.services.bot_service.BotRunner"),
            patch("bot.runner.ExchangeClient"),
        ):
            svc = BotService(config)
            svc._push_event("log", {"msg": "hello"})
            events = svc.get_events()
            assert len(events) >= 1
            assert events[0]["type"] == "log"
            assert events[0]["data"]["msg"] == "hello"

    def test_bot_service_get_events_drains_queue(self):
        """After get_events(), subsequent calls should return empty (queue drained)."""
        from web.services.bot_service import BotService

        config = {
            "exchange": {"symbol": "ETH/USDT:USDT", "timeframe": "15m"},
            "runner": {"poll_interval_seconds": 10, "lookback_candles": 200},
            "risk": {"order_size_eth": 0.1},
        }
        with (
            patch("web.services.bot_service.BotRunner"),
            patch("bot.runner.ExchangeClient"),
        ):
            svc = BotService(config)
            svc._push_event("bar", {"close": 3000})
            first = svc.get_events()
            assert len(first) == 1
            second = svc.get_events()
            assert len(second) == 0


class TestFastAPIApp:
    """RED: FastAPI app should start and serve endpoints."""

    def test_app_creates_without_error(self):
        """create_app() should return a FastAPI instance."""
        from web.app import create_app

        app = create_app()
        assert app is not None
        assert hasattr(app, "router")

    def test_health_endpoint(self):
        """GET /api/bot/status should return valid response."""
        from web.app import create_app
        from fastapi.testclient import TestClient

        app = create_app()
        client = TestClient(app)
        response = client.get("/api/bot/status")
        assert response.status_code == 200
        data = response.json()
        assert "running" in data
        assert "dry_run" in data
        assert "position" in data

    def test_config_endpoint(self):
        """GET /api/config should return config dict."""
        from web.app import create_app
        from fastapi.testclient import TestClient

        app = create_app()
        client = TestClient(app)
        response = client.get("/api/config")
        assert response.status_code in (200, 503)  # 503 if no config loaded

    def test_start_bot_endpoint(self):
        """POST /api/bot/start should accept dry_run param."""
        from web.app import create_app
        from fastapi.testclient import TestClient

        app = create_app()
        client = TestClient(app)
        response = client.post("/api/bot/start", json={"dry_run": True})
        assert response.status_code in (200, 409)  # 409 if already running

    def test_stop_bot_endpoint(self):
        """POST /api/bot/stop should succeed."""
        from web.app import create_app
        from fastapi.testclient import TestClient

        app = create_app()
        client = TestClient(app)
        response = client.post("/api/bot/stop")
        assert response.status_code == 200

    def test_websocket_endpoint_connects(self):
        """WebSocket /ws should accept connections."""
        from web.app import create_app
        from fastapi.testclient import TestClient

        app = create_app()
        client = TestClient(app)
        with client.websocket_connect("/ws") as websocket:
            # Connection should succeed
            assert websocket is not None
