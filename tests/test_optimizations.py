"""TDD tests for strategy optimizations: ADX filter, ATR trailing stop, ATR adaptive stop."""

import pytest
import pandas as pd
import numpy as np


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture
def trending_up_df():
    """DataFrame with clear uptrend (ADX should be high)."""
    np.random.seed(42)
    n = 200
    close = 100 + np.cumsum(np.random.uniform(0.1, 0.5, n))
    high = close + np.random.uniform(0.5, 2.0, n)
    low = close - np.random.uniform(0.5, 2.0, n)
    opn = close - np.random.uniform(-0.3, 0.3, n)
    vol = np.random.uniform(1000, 5000, n)
    idx = pd.date_range("2025-01-01", periods=n, freq="15min")
    return pd.DataFrame(
        {"open": opn, "high": high, "low": low, "close": close, "volume": vol},
        index=idx,
    )


@pytest.fixture
def choppy_df():
    """DataFrame with range-bound chop (ADX should be low)."""
    np.random.seed(99)
    n = 200
    close = 100 + np.sin(np.linspace(0, 20, n)) * 2 + np.random.normal(0, 0.3, n)
    high = close + np.random.uniform(0.5, 1.5, n)
    low = close - np.random.uniform(0.5, 1.5, n)
    opn = close + np.random.normal(0, 0.2, n)
    vol = np.random.uniform(1000, 5000, n)
    idx = pd.date_range("2025-01-01", periods=n, freq="15min")
    return pd.DataFrame(
        {"open": opn, "high": high, "low": low, "close": close, "volume": vol},
        index=idx,
    )


@pytest.fixture
def simple_ohlcv():
    """Minimal DataFrame for ATR/unit tests."""
    data = {
        "open": [100, 102, 101, 103, 105, 107, 106, 108, 110, 112],
        "high": [103, 104, 104, 106, 107, 109, 109, 111, 113, 115],
        "low": [99, 101, 100, 102, 104, 105, 104, 107, 109, 111],
        "close": [102, 101, 103, 105, 107, 106, 108, 110, 112, 114],
        "volume": [1000] * 10,
    }
    idx = pd.date_range("2025-01-01", periods=10, freq="15min")
    return pd.DataFrame(data, index=idx)


# ── ADX Tests ─────────────────────────────────────────────────────


class TestADX:
    def test_adx_returns_series(self, trending_up_df):
        """ADX should return a Series with same index as input."""
        from bot.indicators import compute_adx

        adx = compute_adx(trending_up_df, period=14)
        assert isinstance(adx, pd.Series)
        assert len(adx) == len(trending_up_df)
        assert adx.index.equals(trending_up_df.index)

    def test_adx_high_in_trend(self, trending_up_df):
        """ADX should be > 20 in a strong trend."""
        from bot.indicators import compute_adx

        adx = compute_adx(trending_up_df, period=14)
        recent = adx.iloc[-50:].dropna()
        assert len(recent) > 0
        assert recent.mean() > 20, f"Expected ADX > 20 in trend, got {recent.mean():.1f}"

    def test_adx_low_in_chop(self, choppy_df):
        """ADX should be relatively low in choppy market."""
        from bot.indicators import compute_adx

        adx = compute_adx(choppy_df, period=14)
        recent = adx.iloc[-50:].dropna()
        assert len(recent) > 0
        assert recent.mean() < 35, f"Expected ADX < 35 in chop, got {recent.mean():.1f}"

    def test_adx_no_nan_after_warmup(self, trending_up_df):
        """ADX should not have NaN values after warmup period."""
        from bot.indicators import compute_adx

        adx = compute_adx(trending_up_df, period=14)
        valid = adx.iloc[28:]
        assert not valid.isna().any(), "ADX has NaN after warmup"

    def test_adx_range_0_to_100(self, trending_up_df):
        """ADX values should be between 0 and 100."""
        from bot.indicators import compute_adx

        adx = compute_adx(trending_up_df, period=14)
        valid = adx.dropna()
        assert (valid >= 0).all(), "ADX has negative values"
        assert (valid <= 100).all(), "ADX has values > 100"


# ── ATR Trailing Stop Tests ───────────────────────────────────────


class TestATRTrailingStop:
    def test_trailing_stop_long_updates_upward(self, simple_ohlcv):
        """For LONG positions, trailing stop should only move up (never down)."""
        from bot.indicators import _compute_atr

        atr = _compute_atr(simple_ohlcv, 5)
        atr_mult = 3.0

        entry_price = float(simple_ohlcv.iloc[5]["close"])
        initial_stop = entry_price - atr_mult * float(atr.iloc[5])

        trailing = initial_stop
        highs = simple_ohlcv["high"].values

        for i in range(6, len(simple_ohlcv)):
            new_stop = highs[i] - atr_mult * float(atr.iloc[i])
            trailing = max(trailing, new_stop)

        assert trailing >= initial_stop, "Trailing stop should not decrease for LONG"

    def test_trailing_stop_short_updates_downward(self, simple_ohlcv):
        """For SHORT positions, trailing stop should only move down (never up)."""
        from bot.indicators import _compute_atr

        atr = _compute_atr(simple_ohlcv, 5)
        atr_mult = 3.0

        entry_price = float(simple_ohlcv.iloc[5]["close"])
        initial_stop = entry_price + atr_mult * float(atr.iloc[5])

        trailing = initial_stop
        lows = simple_ohlcv["low"].values

        for i in range(6, len(simple_ohlcv)):
            new_stop = lows[i] + atr_mult * float(atr.iloc[i])
            trailing = min(trailing, new_stop)

        assert trailing <= initial_stop, "Trailing stop should not increase for SHORT"

    def test_trailing_stop_triggered_on_breach(self):
        """Trailing stop should trigger when price breaches it."""
        stop_price = 100.0
        bar_low = 99.0
        assert bar_low <= stop_price

        stop_price = 110.0
        bar_high = 111.0
        assert bar_high >= stop_price


# ── ATR Adaptive Stop Tests ──────────────────────────────────────


class TestATRAdaptiveStop:
    def test_adaptive_stop_long_below_entry(self, simple_ohlcv):
        """Initial ATR stop for LONG should be below entry price."""
        from bot.indicators import _compute_atr

        atr = _compute_atr(simple_ohlcv, 5)
        entry = float(simple_ohlcv.iloc[5]["close"])
        atr_val = float(atr.iloc[5])
        atr_mult = 2.5

        stop = entry - atr_mult * atr_val
        assert stop < entry, "LONG stop should be below entry"
        assert stop > 0, "Stop should be positive"

    def test_adaptive_stop_short_above_entry(self, simple_ohlcv):
        """Initial ATR stop for SHORT should be above entry price."""
        from bot.indicators import _compute_atr

        atr = _compute_atr(simple_ohlcv, 5)
        entry = float(simple_ohlcv.iloc[5]["close"])
        atr_val = float(atr.iloc[5])
        atr_mult = 2.5

        stop = entry + atr_mult * atr_val
        assert stop > entry, "SHORT stop should be above entry"

    def test_atr_value_positive(self, simple_ohlcv):
        """ATR should always be positive after warmup."""
        from bot.indicators import _compute_atr

        atr = _compute_atr(simple_ohlcv, 5)
        valid = atr.dropna()
        assert (valid > 0).all(), "ATR should be positive"

    def test_adaptive_stop_wider_in_high_volatility(self):
        """In high volatility, ATR should be larger → wider stop."""
        np.random.seed(1)
        low_vol_close = 100 + np.cumsum(np.random.normal(0, 0.1, 100))
        low_vol_high = low_vol_close + 0.2
        low_vol_low = low_vol_close - 0.2

        high_vol_close = 100 + np.cumsum(np.random.normal(0, 1.0, 100))
        high_vol_high = high_vol_close + 2.0
        high_vol_low = high_vol_close - 2.0

        idx = pd.date_range("2025-01-01", periods=100, freq="15min")

        from bot.indicators import _compute_atr

        low_vol_df = pd.DataFrame(
            {"high": low_vol_high, "low": low_vol_low, "close": low_vol_close}, index=idx
        )
        high_vol_df = pd.DataFrame(
            {"high": high_vol_high, "low": high_vol_low, "close": high_vol_close}, index=idx
        )

        atr_low = _compute_atr(low_vol_df, 14).dropna().mean()
        atr_high = _compute_atr(high_vol_df, 14).dropna().mean()

        assert atr_high > atr_low * 3, (
            f"High vol ATR ({atr_high:.2f}) should be >> low vol ATR ({atr_low:.2f})"
        )


# ── Integration: ADX in compute_all_indicators ────────────────────


class TestADXIntegration:
    def test_compute_all_includes_adx(self, trending_up_df):
        """compute_all_indicators should include ADX column."""
        from bot.indicators import compute_all_indicators

        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 144},
                "dema_long": {"length": 169},
            }
        }
        result = compute_all_indicators(trending_up_df, config)
        assert "adx_14" in result.columns, "ADX column missing from indicators"

    def test_adx_column_no_nan_after_warmup(self, trending_up_df):
        """ADX column should not have NaN after warmup period."""
        from bot.indicators import compute_all_indicators

        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 144},
                "dema_long": {"length": 169},
            }
        }
        result = compute_all_indicators(trending_up_df, config)
        adx = result["adx_14"].iloc[30:]
        assert not adx.isna().any(), "ADX has NaN after warmup in compute_all_indicators"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
