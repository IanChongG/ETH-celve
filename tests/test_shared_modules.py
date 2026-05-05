"""TDD tests for shared modules: position_sizing.py and order_side.py."""

import pytest


class TestCalculatePositionSize:
    """Tests for bot.position_sizing.calculate_position_size."""

    def test_returns_eth_amount_for_valid_inputs(self):
        from bot.position_sizing import calculate_position_size

        size = calculate_position_size(capital=5000.0, price=3000.0)
        assert size > 0, "Should return positive ETH amount"
        assert abs(size - 8.3) < 0.01, f"Expected ~8.3, got {size}"

    def test_returns_zero_when_capital_is_zero(self):
        from bot.position_sizing import calculate_position_size

        assert calculate_position_size(capital=0.0, price=3000.0) == 0.0

    def test_returns_zero_when_capital_is_negative(self):
        from bot.position_sizing import calculate_position_size

        assert calculate_position_size(capital=-100.0, price=3000.0) == 0.0

    def test_returns_zero_when_price_is_zero(self):
        from bot.position_sizing import calculate_position_size

        assert calculate_position_size(capital=5000.0, price=0.0) == 0.0

    def test_returns_zero_when_price_is_negative(self):
        from bot.position_sizing import calculate_position_size

        assert calculate_position_size(capital=5000.0, price=-100.0) == 0.0

    def test_respects_custom_capital_pct(self):
        from bot.position_sizing import calculate_position_size

        size_default = calculate_position_size(
            capital=5000.0, price=3000.0, capital_pct=5.0
        )
        size_double = calculate_position_size(
            capital=5000.0, price=3000.0, capital_pct=10.0
        )
        assert abs(size_double - size_default * 2) < 0.15  # contract rounding tolerance

    def test_respects_custom_leverage(self):
        from bot.position_sizing import calculate_position_size

        size_100x = calculate_position_size(capital=5000.0, price=3000.0, leverage=100)
        size_50x = calculate_position_size(capital=5000.0, price=3000.0, leverage=50)
        assert abs(size_100x - size_50x * 2) < 0.15  # contract rounding tolerance

    def test_minimum_one_contract(self):
        from bot.position_sizing import calculate_position_size

        size = calculate_position_size(capital=5.0, price=3000.0)
        assert size >= 0.1, f"Should be >= 0.1 ETH, got {size}"


class TestResolveOrderSide:
    """Tests for bot.order_side.resolve_order_side."""

    def test_buy_open_returns_buy_long(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("buy", reduce_only=False)
        assert order_side == "buy" and pos_side == "long"

    def test_sell_open_returns_sell_short(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("sell", reduce_only=False)
        assert order_side == "sell" and pos_side == "short"

    def test_sell_reduce_returns_sell_long(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("sell", reduce_only=True)
        assert order_side == "sell" and pos_side == "long"

    def test_buy_reduce_returns_buy_short(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("buy", reduce_only=True)
        assert order_side == "buy" and pos_side == "short"

    def test_uppercase_buy_normalised(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("BUY", reduce_only=False)
        assert order_side == "buy" and pos_side == "long"

    def test_uppercase_sell_normalised(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("SELL", reduce_only=False)
        assert order_side == "sell" and pos_side == "short"

    def test_unknown_side_defaults_to_sell(self):
        from bot.order_side import resolve_order_side

        order_side, pos_side = resolve_order_side("unknown", reduce_only=False)
        assert order_side == "sell" and pos_side == "short"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
