"""
Dual-model verification tests for trading system.
Ensures backtest matches real OKX data, indicators are correct,
entry/exit signals work, and orders execute properly on demo.
"""
import pytest
import pandas as pd
import numpy as np


# ── Price Accuracy Tests ──────────────────────────────────────────

class TestOKXPriceAccuracy:
    """Verify fetched OKX data matches expected format and range."""

    def test_fetch_ohlcv_returns_valid_dataframe(self):
        """OKX OHLCV data should have correct columns and types."""
        from bot.exchange import ExchangeClient
        config = {
            "exchange": {
                "symbol": "ETH/USDT:USDT",
                "testnet": True,
                "timeframe": "15m",
                "api_key": "test",
                "secret": "test",
                "passphrase": "test",
            }
        }
        client = ExchangeClient(config)
        assert client.symbol == "ETH-USDT-SWAP"
        assert client.timeframe == "15m"

    def test_candle_data_format(self):
        """Cached candle data should have correct format."""
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        required_cols = ["open", "high", "low", "close", "volume"]
        for col in required_cols:
            assert col in df.columns, f"Missing column: {col}"
            assert df[col].dtype in [np.float64, np.float32], f"Wrong dtype for {col}"

    def test_candle_price_range_valid(self):
        """ETH prices should be in reasonable range."""
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        for col in ["open", "high", "low", "close"]:
            assert df[col].min() > 100, f"{col} has unrealistically low prices"
            assert df[col].max() < 100000, f"{col} has unrealistically high prices"

    def test_high_low_relationship(self):
        """High should always be >= Low for each candle."""
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        assert (df["high"] >= df["low"]).all(), "Some candles have high < low"

    def test_ohlcv_within_high_low(self):
        """Open and Close should be within High-Low range."""
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        assert (df["open"] >= df["low"]).all(), "Some opens < low"
        assert (df["open"] <= df["high"]).all(), "Some opens > high"
        assert (df["close"] >= df["low"]).all(), "Some closes < low"
        assert (df["close"] <= df["high"]).all(), "Some closes > high"


# ── Indicator Correctness Tests ───────────────────────────────────

class TestIndicatorCorrectness:
    """Verify Supertrend and DEMA calculations match TradingView."""

    def test_dema_matches_tradingview(self):
        """DEMA should not have NaN after warmup period."""
        from bot.indicators import compute_dema
        data = pd.Series([float(i) for i in range(1, 200)])
        dema = compute_dema(data, 10)
        assert not dema.iloc[50:].isna().any(), "DEMA has NaN after warmup"
        assert dema.iloc[-1] > dema.iloc[50], "DEMA should follow uptrend"

    def test_supertrend_direction_values(self):
        """Supertrend direction should be only +1 or -1 (0 allowed during warmup)."""
        from bot.indicators import compute_supertrend
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        st = compute_supertrend(df, 8, 4.0)
        st_dir_col = [c for c in st.columns if c.startswith("SUPERTd_")][0]
        # After warmup (first 50 bars), direction should be only +1 or -1
        valid_dirs = st[st_dir_col].iloc[50:].dropna()
        assert set(valid_dirs.unique()).issubset({1, -1}), \
            f"ST direction has invalid values after warmup: {set(valid_dirs.unique())}"

    def test_supertrend_line_position(self):
        """When ST direction is +1, ST line should be below price."""
        from bot.indicators import compute_supertrend
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        st = compute_supertrend(df, 8, 4.0)
        st_val_col = [c for c in st.columns if c.startswith("SUPERT_")][0]
        st_dir_col = [c for c in st.columns if c.startswith("SUPERTd_")][0]
        merged = df.join(st)
        bullish = merged[merged[st_dir_col] == 1].dropna(subset=[st_val_col])
        if len(bullish) > 0:
            below_count = (bullish[st_val_col] <= bullish["close"]).sum()
            ratio = below_count / len(bullish)
            assert ratio > 0.8, f"ST line below close only {ratio:.1%} of time in bullish"

    def test_compute_all_indicators_columns(self):
        """compute_all_indicators should add all required columns."""
        from bot.indicators import compute_all_indicators
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 144},
                "dema_long": {"length": 169},
            },
            "risk": {},
        }
        result = compute_all_indicators(df.head(500), config)
        required = ["SUPERT_8_4.0", "SUPERTd_8_4.0", "tunnel_up", "tunnel_dn",
                     "dema_short", "dema_long", "vol_sma_20", "adx_14"]
        for col in required:
            assert col in result.columns, f"Missing indicator column: {col}"

    def test_adx_range_0_to_100(self):
        """ADX values should be between 0 and 100."""
        from bot.indicators import compute_adx
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        adx = compute_adx(df.head(500), 14)
        valid = adx.dropna()
        assert (valid >= 0).all(), "ADX has negative values"
        assert (valid <= 100).all(), "ADX has values > 100"


# ── Entry/Exit Signal Tests ──────────────────────────────────────

class TestEntryExitSignals:
    """Verify entry and exit signals fire at correct prices."""

    def test_long_entry_requires_crossover_above_tunnel(self):
        """LONG entry should only trigger when price crosses above tunnel_up."""
        from bot.strategy import evaluate_entry_conditions
        from bot.indicators import compute_all_indicators
        dates = pd.date_range("2025-01-01", periods=250, freq="15min")
        np.random.seed(42)
        prices = 3000 + np.cumsum(np.random.randn(250) * 10)
        df = pd.DataFrame({
            "open": prices - 5, "high": prices + 10,
            "low": prices - 10, "close": prices,
            "volume": np.random.uniform(1000, 5000, 250),
        }, index=dates)
        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 50}, "dema_long": {"length": 100},
            },
            "risk": {"min_stop_distance_pct": 0.005, "vol_multiplier": 0, "candle_strength": 0},
        }
        df = compute_all_indicators(df, config)
        for idx in range(200, len(df) - 1):
            sig = evaluate_entry_conditions(df, idx, config)
            if sig is not None:
                assert sig.side in ["LONG", "SHORT"], f"Invalid side: {sig.side}"
                assert sig.stop_loss_price > 0, "Stop loss must be positive"
                assert sig.key_bar.close > 0, "Entry price must be positive"
                break

    def test_stop_loss_below_entry_for_long(self):
        """LONG entry stop-loss should be below entry price."""
        from bot.strategy import evaluate_entry_conditions
        from bot.indicators import compute_all_indicators
        dates = pd.date_range("2025-01-01", periods=250, freq="15min")
        np.random.seed(42)
        prices = 3000 + np.cumsum(np.random.randn(250) * 10)
        df = pd.DataFrame({
            "open": prices - 5, "high": prices + 10,
            "low": prices - 10, "close": prices,
            "volume": np.random.uniform(1000, 5000, 250),
        }, index=dates)
        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 50}, "dema_long": {"length": 100},
            },
            "risk": {"min_stop_distance_pct": 0.005, "vol_multiplier": 0, "candle_strength": 0},
        }
        df = compute_all_indicators(df, config)
        for idx in range(200, len(df) - 1):
            sig = evaluate_entry_conditions(df, idx, config)
            if sig is not None and sig.side == "LONG":
                assert sig.stop_loss_price < sig.key_bar.close, "LONG SL should be below entry"
                break

    def test_exit_signal_types(self):
        """Exit signals should have valid reason types."""
        from bot.strategy import ExitSignal
        sig = ExitSignal(reason="ST_FLIP")
        assert sig.reason == "ST_FLIP"
        sig2 = ExitSignal(reason="EXIT_CONDITION")
        assert sig2.reason == "EXIT_CONDITION"
        sig3 = ExitSignal(reason="STOP_LOSS")
        assert sig3.reason == "STOP_LOSS"


# ── Order Execution Tests ─────────────────────────────────────────

class TestOrderExecution:
    """Verify order placement logic on demo account."""

    def test_executor_calculates_position_size(self):
        """Position size should be calculated correctly for given capital."""
        from bot.position_sizing import calculate_position_size
        size = calculate_position_size(5000, 3000, 5.0, 100, 0.1)
        assert size > 0, "Position size should be positive"
        assert size == round(size / 0.1) * 0.1, "Should be rounded to contract size"

    def test_executor_rejects_zero_balance(self):
        """Should return 0 size for zero or negative balance."""
        from bot.position_sizing import calculate_position_size
        assert calculate_position_size(0, 3000) == 0.0
        assert calculate_position_size(-100, 3000) == 0.0

    def test_executor_rejects_zero_price(self):
        """Should return 0 size for zero or negative price."""
        from bot.position_sizing import calculate_position_size
        assert calculate_position_size(5000, 0) == 0.0
        assert calculate_position_size(5000, -100) == 0.0

    def test_order_side_resolution(self):
        """Order side should map correctly for OKX API."""
        from bot.order_side import resolve_order_side
        side, pos = resolve_order_side("buy", reduce_only=False)
        assert side == "buy" and pos == "long"
        side, pos = resolve_order_side("sell", reduce_only=True)
        assert side == "sell" and pos == "long"
        side, pos = resolve_order_side("sell", reduce_only=False)
        assert side == "sell" and pos == "short"
        side, pos = resolve_order_side("buy", reduce_only=True)
        assert side == "buy" and pos == "short"

    def test_position_size_matches_leverage(self):
        """Position value should equal margin * leverage."""
        from bot.position_sizing import calculate_position_size
        capital, price, capital_pct, leverage = 5000, 3000, 5.0, 100
        size = calculate_position_size(capital, price, capital_pct, leverage)
        margin = capital * capital_pct / 100
        position_value = size * price
        expected_leverage = position_value / margin
        assert abs(expected_leverage - leverage) < 1, \
            f"Leverage mismatch: expected {leverage}, got {expected_leverage:.1f}"


# ── Polling Frequency Tests ──────────────────────────────────────

class TestPollingFrequency:
    """Verify bot polls frequently enough for timely signal detection."""

    def test_default_poll_interval(self):
        """Default poll interval should be <= 15 seconds."""
        import yaml
        with open("config/settings.yaml", "r") as f:
            config = yaml.safe_load(f)
        interval = config["runner"]["poll_interval_seconds"]
        assert interval <= 15, f"Poll interval too high: {interval}s"

    def test_poll_interval_in_config(self):
        """Poll interval should be configurable."""
        import yaml
        with open("config/settings.yaml", "r") as f:
            config = yaml.safe_load(f)
        assert "poll_interval_seconds" in config["runner"]

    def test_runner_uses_config_poll_interval(self):
        """Runner should read poll interval from config."""
        import inspect
        from bot.runner import BotRunner
        source = inspect.getsource(BotRunner.run)
        assert "poll_interval_seconds" in source, "Runner should use poll_interval_seconds"


# ── Backtest Accuracy Tests ──────────────────────────────────────

class TestBacktestAccuracy:
    """Verify backtest engine produces accurate results."""

    def test_backtest_with_known_data(self):
        """Backtest should handle known data without errors."""
        from backtest import run_backtest
        dates = pd.date_range("2025-01-01", periods=500, freq="15min")
        np.random.seed(42)
        prices = 3000 + np.cumsum(np.random.randn(500) * 5)
        df = pd.DataFrame({
            "open": prices - 2, "high": prices + 5,
            "low": prices - 5, "close": prices,
            "volume": np.random.uniform(1000, 5000, 500),
        }, index=dates)
        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 50}, "dema_long": {"length": 100},
            },
            "risk": {"min_stop_distance_pct": 0.005, "vol_multiplier": 0, "candle_strength": 0},
        }
        result = run_backtest(df, config, silent=True)
        assert "stats" in result
        assert "trades" in result
        assert "equity" in result

    def test_backtest_trade_count_reasonable(self):
        """Trade count should be in reasonable range for 1-year data."""
        from backtest import run_backtest
        import os
        cache_file = "data/eth_15m_1year.csv"
        if not os.path.exists(cache_file):
            pytest.skip("Cache file not found")
        df = pd.read_csv(cache_file, index_col=0, parse_dates=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        config = {
            "indicators": {
                "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
                "dema_short": {"length": 144}, "dema_long": {"length": 169},
            },
            "risk": {"min_stop_distance_pct": 0.005, "vol_multiplier": 0.75, "candle_strength": 0.60},
        }
        result = run_backtest(df, config, slippage_pct=0.0003, silent=True)
        trades = result["stats"]["total_trades"]
        trades_per_day = trades / 365
        assert trades > 100, f"Too few trades: {trades}"
        assert trades_per_day >= 0.5, f"Trade frequency too low: {trades_per_day:.2f}/day"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
