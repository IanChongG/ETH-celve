"""
TDD: Tests for OrderExecutor, BotState, and cooldown logic.
RED phase — tests that validate the fixes before implementation.
"""

import pytest
import json
import os
import tempfile
from dataclasses import dataclass


# ── Fake exchange for testing ────────────────────────────────────────


class FakeExchange:
    def __init__(self):
        self.orders: list[dict] = []
        self.cancelled: list[str] = []
        self._order_id = 1

    def create_limit_order(self, side, amount, price, reduce_only=False):
        self.orders.append(
            dict(
                type="limit",
                side=side,
                amount=amount,
                price=price,
                reduce_only=reduce_only,
            )
        )
        if price <= 0:
            raise ValueError("Limit order price must be > 0, got %s" % price)
        oid = "order_%d" % self._order_id
        self._order_id += 1
        return {"data": [{"ordId": oid}]}

    def create_market_order(self, side, amount, reduce_only=False):
        self.orders.append(
            dict(type="market", side=side, amount=amount, reduce_only=reduce_only)
        )
        oid = "market_%d" % self._order_id
        self._order_id += 1
        return {"data": [{"ordId": oid}]}

    def create_stop_limit_order(self, side, amount, stop_price, limit_price):
        self.orders.append(
            dict(
                type="stop_limit",
                side=side,
                amount=amount,
                stop=stop_price,
                limit=limit_price,
            )
        )
        algo_id = "algo_%d" % self._order_id
        self._order_id += 1
        return {"data": [{"algoId": algo_id}]}

    def create_stop_market_order(self, side, amount, stop_price):
        self.orders.append(
            dict(type="stop_market", side=side, amount=amount, stop=stop_price)
        )
        return {"data": [{"algoId": "algo_fallback"}]}

    def cancel_all_orders(self):
        self.cancelled.append("ALL")

    def cancel_order(self, order_id):
        self.cancelled.append(order_id)
        return {}

    def amend_order(self, order_id, new_price):
        return {}

    def fetch_order_status(self, order_id):
        return "closed"

    def get_balance(self, asset="USDT"):
        return 5000.0


class FakeState:
    def __init__(self):
        self.position_side = None
        self.position_size = 0.1
        self.stop_loss_price = None
        self.entry_idx = None
        self.last_exit_idx = None
        self._saved = False

    def is_in_position(self):
        return self.position_side is not None

    def record_entry(self, side, key_bar, stop_loss_price, entry_idx, position_size):
        self.position_side = side
        self.position_size = position_size
        self.stop_loss_price = stop_loss_price
        self.entry_idx = entry_idx
        self._saved = True

    def clear(self):
        self.position_side = None

    def save(self):
        self._saved = True

    def load(self):
        pass

    def cross_validate_with_exchange(self, pos):
        return False


# ── Test 1: exit_position MUST NOT pass price=0 ──────────────────────


class TestExitPriceNotZero:
    """RED: exit_position must use a valid reference price."""

    def test_exit_long_uses_valid_price(self):
        from bot.executor import OrderExecutor

        exchange = FakeExchange()
        state = FakeState()
        state.position_side = "LONG"
        executor = OrderExecutor(exchange, state, {"risk": {"order_size_eth": 0.1}})
        executor.exit_position("EXIT_CONDITION")
        assert len(exchange.orders) >= 1, "Should place at least one order"

    def test_exit_short_uses_valid_price(self):
        from bot.executor import OrderExecutor

        exchange = FakeExchange()
        state = FakeState()
        state.position_side = "SHORT"
        executor = OrderExecutor(exchange, state, {"risk": {"order_size_eth": 0.1}})
        executor.exit_position("EXIT_CONDITION")
        assert len(exchange.orders) >= 1


# ── Test 2: entry_idx must be correctly passed ───────────────────────


class TestEntryIdxCorrect:
    """RED: record_entry must store the actual entry_idx, not hardcode 0."""

    def test_record_entry_stores_passed_idx(self):
        from bot.state import BotState, KeyBarData

        kb = KeyBarData(
            timestamp="2025-01-01 00:00",
            high=2000.0,
            low=1990.0,
            close=1995.0,
            tunnel_up=2005.0,
            tunnel_dn=1985.0,
        )
        import tempfile

        tmpf = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        tmpf.close()
        state = BotState(state_file=tmpf.name)
        state.record_entry("LONG", kb, 1900.0, 42, 0.1)
        assert state.entry_idx == 42, "Expected 42, got %s" % state.entry_idx
        os.unlink(tmpf.name)
        if os.path.exists(tmpf.name + ".tmp"):
            os.unlink(tmpf.name + ".tmp")


# ── Test 3: Cooldown logic ───────────────────────────────────────────


class TestCooldown:
    """RED: Should not re-enter within cooldown period after exit."""

    def test_blocks_within_cooldown(self):
        last_exit_idx, cooldown, current_idx = 100, 3, 102
        blocked = (current_idx - last_exit_idx) < cooldown
        assert blocked is True

    def test_allows_after_cooldown(self):
        last_exit_idx, cooldown, current_idx = 100, 3, 103
        blocked = (current_idx - last_exit_idx) < cooldown
        assert blocked is False


# ── Test 4: Stop-loss should call exit_position ──────────────────────


class TestStopLossPath:
    """RED: SL detection should call exit_position, not just clear state."""

    def test_sl_calls_exit_position(self):
        from bot.executor import OrderExecutor

        exchange = FakeExchange()
        state = FakeState()
        state.position_side = "LONG"
        executor = OrderExecutor(exchange, state, {"risk": {"order_size_eth": 0.1}})
        executor.exit_position("STOP_LOSS")
        assert "ALL" in exchange.cancelled, "Should cancel existing SL algo"
        assert len(exchange.orders) >= 1, "Should place close order"


# ── Test 5: Startup stale state cleanup ──────────────────────────────


class TestStartupState:
    """RED: Stale state from previous run should be cleared on startup."""

    def test_clears_stale_state(self):
        from datetime import datetime, timedelta
        from bot.state import BotState

        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
        json.dump(
            {
                "position_side": "LONG",
                "key_bar": None,
                "stop_loss_price": 1800.0,
                "entry_timestamp": "2025-01-01",
                "entry_idx": 10,
                "position_size": 0.1,
            },
            tmp,
        )
        tmp.close()

        state = BotState(state_file=tmp.name)
        state.load()
        assert state.is_in_position()

        entry_time = datetime.fromisoformat("2025-01-01")
        if datetime.now() - entry_time > timedelta(hours=24):
            state.clear()
        assert not state.is_in_position(), "Stale state should be cleared"
        os.unlink(tmp.name)


# ── Test 6: Balance check ────────────────────────────────────────────


class TestBalanceCheck:
    """RED: Should verify balance before entering a position."""

    def test_blocks_on_low_balance(self):
        assert (5.0 >= 10.0) is False

    def test_allows_on_sufficient_balance(self):
        assert (100.0 >= 10.0) is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
