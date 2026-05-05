"""
Short-term (3m) backtest for ETH-USDT-SWAP.
Strategy: EMA trend filter + RSI momentum + ATR volatility filter.
Designed by DeepSeek + Claude dual-model analysis.
"""

import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta, timezone
from loguru import logger


def _create_session() -> requests.Session:
    """Create a requests session with retry strategy for SSL errors."""
    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=1.0,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session

SYMBOL = "ETH-USDT-SWAP"
API_URL = "https://www.okx.com/api/v5/market/history-candles"
CACHE_FILE_3M = str(Path(__file__).resolve().parent / "data" / "eth_3m_3months.csv")

# ── Indicator Functions ─────────────────────────────────────────


def compute_ema(series: pd.Series, length: int) -> pd.Series:
    """EMA with SMA seed (matching TradingView)."""
    alpha = 2.0 / (length + 1.0)
    ema = pd.Series(np.nan, index=series.index, dtype=float)
    if len(series) >= length:
        ema.iloc[length - 1] = float(series.iloc[:length].mean())
    values = series.values.astype(float)
    ema_vals = ema.values.copy()
    for i in range(length, len(values)):
        if np.isnan(ema_vals[i - 1]):
            continue
        ema_vals[i] = alpha * values[i] + (1.0 - alpha) * ema_vals[i - 1]
    return pd.Series(ema_vals, index=series.index)


def compute_rsi(series: pd.Series, period: int = 7) -> pd.Series:
    """RSI matching TradingView's ta.rsi()."""
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    alpha = 1.0 / period
    avg_gain = pd.Series(np.nan, index=series.index, dtype=float)
    avg_loss = pd.Series(np.nan, index=series.index, dtype=float)

    if len(series) > period:
        avg_gain.iloc[period] = float(gain.iloc[1 : period + 1].mean())
        avg_loss.iloc[period] = float(loss.iloc[1 : period + 1].mean())

        for i in range(period + 1, len(series)):
            avg_gain.iloc[i] = alpha * float(gain.iloc[i]) + (1 - alpha) * float(avg_gain.iloc[i - 1])
            avg_loss.iloc[i] = alpha * float(loss.iloc[i]) + (1 - alpha) * float(avg_loss.iloc[i - 1])

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return rsi


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ATR using Wilder's smoothing."""
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)

    alpha = 1.0 / period
    atr = pd.Series(np.nan, index=df.index, dtype=float)
    if len(tr) >= period:
        atr.iloc[period - 1] = float(tr.iloc[:period].mean())
    vals = tr.values.astype(float)
    atr_vals = atr.values.copy()
    for i in range(period, len(vals)):
        if np.isnan(atr_vals[i - 1]):
            continue
        atr_vals[i] = alpha * vals[i] + (1 - alpha) * atr_vals[i - 1]
    return pd.Series(atr_vals, index=df.index)


def compute_chandelier_exit(df: pd.DataFrame, period: int = 22, mult: float = 3.0):
    """Chandelier Exit: trailing stop based on highest high / lowest low + ATR."""
    atr = compute_atr(df, 14)
    highest = df["high"].rolling(period).max()
    lowest = df["low"].rolling(period).min()

    long_stop = highest - mult * atr
    short_stop = lowest + mult * atr
    return long_stop, short_stop


def add_indicators(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Add all indicators needed for the short-term strategy."""
    ema_len = config.get("ema_length", 50)
    rsi_len = config.get("rsi_length", 7)
    atr_len = config.get("atr_length", 14)
    atr_median_len = config.get("atr_median_length", 20)
    chandelier_period = config.get("chandelier_period", 22)
    chandelier_mult = config.get("chandelier_mult", 3.0)

    df["ema"] = compute_ema(df["close"], ema_len)
    df["rsi"] = compute_rsi(df["close"], rsi_len)
    df["atr"] = compute_atr(df, atr_len)
    df["atr_median"] = df["atr"].rolling(atr_median_len).median()
    df["rsi_prev"] = df["rsi"].shift(1)

    df["ch_long_stop"], df["ch_short_stop"] = compute_chandelier_exit(
        df, chandelier_period, chandelier_mult
    )

    df["prev_high"] = df["high"].shift(1)
    df["prev_low"] = df["low"].shift(1)

    return df


# ── Data Fetching ─────────────────────────────────────────────────


def fetch_3m_candles(days: int = 90) -> pd.DataFrame:
    """Fetch 3m candles from OKX or load from cache."""
    import os

    if os.path.exists(CACHE_FILE_3M):
        logger.info("Loading cached 3m data from {}", CACHE_FILE_3M)
        df = pd.read_csv(CACHE_FILE_3M, index_col=0, parse_dates=True)
        logger.info("  {} candles, {} to {}", len(df), df.index[0], df.index[-1])
        return df

    limit = 100
    all_rows = {}
    session = _create_session()

    end_time = datetime.now(timezone.utc).replace(tzinfo=None)
    start_target = end_time - timedelta(days=days)
    start_ms = int(start_target.timestamp() * 1000)
    after_ms = int(end_time.timestamp() * 1000)

    logger.info("Fetching {} days of 3m data from OKX...", days)

    for batch in range(5000):
        params = {
            "instId": SYMBOL,
            "bar": "3m",
            "limit": limit,
            "after": str(after_ms),
        }

        data = None
        for attempt in range(5):
            try:
                resp = session.get(API_URL, params=params, timeout=30)
                data = resp.json()
                break
            except (requests.exceptions.SSLError, requests.exceptions.ConnectionError) as e:
                logger.warning("SSL/Connection error batch {} attempt {}: {}", batch, attempt + 1, e)
                time.sleep(2 ** attempt)
            except Exception as e:
                logger.warning("Error batch {} attempt {}: {}", batch, attempt + 1, e)
                if attempt == 4:
                    raise
                time.sleep(1)

        if data is None:
            logger.error("Batch {}: failed after 5 attempts, stopping", batch)
            break

        if data.get("code") != "0":
            logger.error("Batch {}: error {}", batch, data.get("msg"))
            break

        candles = data["data"]
        if not candles:
            break

        added = 0
        oldest = float("inf")
        for c in candles:
            ts = int(c[0])
            oldest = min(oldest, ts)
            if ts not in all_rows:
                all_rows[ts] = c
                added += 1

        if batch % 100 == 0:
            logger.info("  Batch {}: +{} new, total={}", batch, added, len(all_rows))

        if oldest <= start_ms:
            break

        after_ms = oldest
        time.sleep(0.05)

    if not all_rows:
        logger.error("No data fetched")
        return pd.DataFrame()

    rows = sorted(all_rows.values(), key=lambda r: int(r[0]))
    df = pd.DataFrame(
        [[int(r[0]), r[1], r[2], r[3], r[4], r[5]] for r in rows],
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)

    df.to_csv(CACHE_FILE_3M)
    logger.info("Saved {} candles to {}", len(df), CACHE_FILE_3M)
    return df


# ── Backtest Engine ───────────────────────────────────────────────


ST_CONFIG = {
    "ema_length": 50,
    "rsi_length": 7,
    "rsi_oversold": 35,
    "rsi_overbought": 65,
    "atr_length": 14,
    "atr_median_length": 20,
    "chandelier_period": 22,
    "chandelier_mult": 3.0,
    "tp_atr_mult": 1.5,
    "sl_atr_mult": 0.8,
    "max_hold_bars": 15,
    "cooldown_bars": 2,
    "min_atr_filter": True,
}

CAPITAL = 5000.0
CAPITAL_PCT = 3.0
LEVERAGE = 100
FEE = 0.0005
SLIPPAGE = 0.0003


def run_shortterm_backtest(
    df: pd.DataFrame,
    config: dict = None,
    capital: float = CAPITAL,
    capital_pct: float = CAPITAL_PCT,
    leverage: int = LEVERAGE,
    silent: bool = False,
) -> dict:
    """Run short-term strategy backtest."""
    if config is None:
        config = ST_CONFIG

    df = add_indicators(df.copy(), config)

    warmup = max(config.get("ema_length", 50), config.get("chandelier_period", 22)) + 10

    position = None
    trades = []
    equity = [capital]
    equity_times = [df.index[0]]
    initial = capital
    cooldown_until = 0

    tp_mult = config.get("tp_atr_mult", 1.5)
    sl_mult = config.get("sl_atr_mult", 0.8)
    max_hold = config.get("max_hold_bars", 15)
    cooldown_bars = config.get("cooldown_bars", 2)

    for i in range(warmup, len(df)):
        bar = df.iloc[i]

        required = ["ema", "rsi", "rsi_prev", "atr", "atr_median", "ch_long_stop", "ch_short_stop"]
        if any(pd.isna(bar[c]) for c in required):
            continue

        close = float(bar["close"])
        ema = float(bar["ema"])
        rsi = float(bar["rsi"])
        rsi_prev = float(bar["rsi_prev"])
        atr = float(bar["atr"])
        atr_median = float(bar["atr_median"])
        prev_high = float(bar["prev_high"]) if not pd.isna(bar["prev_high"]) else close
        prev_low = float(bar["prev_low"]) if not pd.isna(bar["prev_low"]) else close

        if position is None:
            if i < cooldown_until:
                continue

            if config.get("min_atr_filter", True) and atr < atr_median:
                continue

            # LONG entry
            if close > ema and rsi_prev < config.get("rsi_oversold", 35) and rsi >= config.get("rsi_oversold", 35):
                if close > prev_high:
                    entry_price = close * (1 + SLIPPAGE)
                    sl_price = entry_price - sl_mult * atr
                    tp_price = entry_price + tp_mult * atr

                    pos_size = calculate_position_size(capital, entry_price, capital_pct, leverage)
                    if pos_size > 0:
                        position = {
                            "side": "LONG",
                            "entry_idx": i,
                            "entry_price": entry_price,
                            "sl": sl_price,
                            "tp": tp_price,
                            "pos_size": pos_size,
                            "entry_time": str(bar.name),
                        }

            # SHORT entry
            elif close < ema and rsi_prev > config.get("rsi_overbought", 65) and rsi <= config.get("rsi_overbought", 65):
                if close < prev_low:
                    entry_price = close * (1 - SLIPPAGE)
                    sl_price = entry_price + sl_mult * atr
                    tp_price = entry_price - tp_mult * atr

                    pos_size = calculate_position_size(capital, entry_price, capital_pct, leverage)
                    if pos_size > 0:
                        position = {
                            "side": "SHORT",
                            "entry_idx": i,
                            "entry_price": entry_price,
                            "sl": sl_price,
                            "tp": tp_price,
                            "pos_size": pos_size,
                            "entry_time": str(bar.name),
                        }
        else:
            side = position["side"]
            entry_price = position["entry_price"]
            sl = position["sl"]
            tp = position["tp"]
            pos_size = position["pos_size"]
            bars_held = i - position["entry_idx"]

            exit_price = None
            exit_reason = ""

            if side == "LONG":
                ch_stop = float(bar["ch_long_stop"])
                if not pd.isna(ch_stop) and ch_stop > sl:
                    sl = ch_stop
                    position["sl"] = sl

                if float(bar["low"]) <= sl:
                    exit_price = sl * (1 - SLIPPAGE)
                    exit_reason = "STOP_LOSS"
                elif float(bar["high"]) >= tp:
                    exit_price = tp * (1 - SLIPPAGE)
                    exit_reason = "TAKE_PROFIT"
                elif bars_held >= max_hold:
                    exit_price = close * (1 - SLIPPAGE)
                    exit_reason = "MAX_HOLD"
            else:
                ch_stop = float(bar["ch_short_stop"])
                if not pd.isna(ch_stop) and ch_stop < sl:
                    sl = ch_stop
                    position["sl"] = sl

                if float(bar["high"]) >= sl:
                    exit_price = sl * (1 + SLIPPAGE)
                    exit_reason = "STOP_LOSS"
                elif float(bar["low"]) <= tp:
                    exit_price = tp * (1 + SLIPPAGE)
                    exit_reason = "TAKE_PROFIT"
                elif bars_held >= max_hold:
                    exit_price = close * (1 + SLIPPAGE)
                    exit_reason = "MAX_HOLD"

            if exit_price is not None:
                if side == "LONG":
                    pnl_pct = (exit_price - entry_price) / entry_price
                else:
                    pnl_pct = (entry_price - exit_price) / entry_price

                pnl = pnl_pct * pos_size * entry_price
                entry_fee = pos_size * entry_price * FEE
                exit_fee = pos_size * exit_price * FEE
                pnl -= entry_fee + exit_fee
                capital += pnl

                trades.append({
                    "entry_time": position["entry_time"],
                    "exit_time": str(bar.name),
                    "side": side,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "sl": position["sl"],
                    "tp": tp,
                    "pos_size": round(pos_size, 4),
                    "reason": exit_reason,
                    "pnl_usd": round(pnl, 2),
                    "bars_held": bars_held,
                })

                cooldown_until = i + cooldown_bars

                if len(trades) >= 2 and trades[-1]["pnl_usd"] <= 0 and trades[-2]["pnl_usd"] <= 0:
                    cooldown_until = i + 10

                position = None

        if i % 20 == 0:
            equity.append(capital)
            equity_times.append(bar.name)

    if position:
        close = float(df.iloc[-1]["close"])
        side = position["side"]
        entry_price = position["entry_price"]
        pos_size = position["pos_size"]

        if side == "LONG":
            exit_price = close * (1 - SLIPPAGE)
            pnl_pct = (exit_price - entry_price) / entry_price
        else:
            exit_price = close * (1 + SLIPPAGE)
            pnl_pct = (entry_price - exit_price) / entry_price

        pnl = pnl_pct * pos_size * entry_price
        entry_fee = pos_size * entry_price * FEE
        exit_fee = pos_size * exit_price * FEE
        pnl -= entry_fee + exit_fee
        capital += pnl

        trades.append({
            "entry_time": position["entry_time"],
            "exit_time": str(df.index[-1]),
            "side": side,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "sl": position["sl"],
            "tp": position["tp"],
            "pos_size": round(pos_size, 4),
            "reason": "END_OF_DATA",
            "pnl_usd": round(pnl, 2),
            "bars_held": len(df) - 1 - position["entry_idx"],
        })

    equity.append(capital)
    equity_times.append(df.index[-1])

    tdf = pd.DataFrame(trades) if trades else pd.DataFrame()
    if len(tdf) == 0:
        return {"stats": {"total_trades": 0}, "trades": [], "equity": pd.Series(equity, index=equity_times)}

    wins = tdf[tdf["pnl_usd"] > 0]
    losses = tdf[tdf["pnl_usd"] <= 0]

    eq_s = pd.Series(equity, index=equity_times)
    peak = eq_s.cummax()
    max_dd = ((eq_s - peak) / peak * 100).min()

    backtest_hours = max((df.index[-1] - df.index[warmup]).total_seconds() / 3600, 1)
    trades_per_day = len(tdf) / (backtest_hours / 24)

    rets = np.array(tdf["pnl_usd"].values, dtype=float)
    rets_std = float(np.std(rets))
    trades_per_year = trades_per_day * 365
    sharpe = (float(np.mean(rets)) / rets_std) * np.sqrt(trades_per_year) if rets_std > 0 else 0.0

    tw = wins["pnl_usd"].sum()
    tl = abs(losses["pnl_usd"].sum())
    pf = tw / tl if tl > 0 else float("inf")

    stats = {
        "total_trades": len(tdf),
        "winning": len(wins),
        "losing": len(losses),
        "win_rate": round(len(wins) / len(tdf) * 100, 1),
        "total_pnl": round(tdf["pnl_usd"].sum(), 2),
        "total_return": round((capital - initial) / initial * 100, 2),
        "initial": initial,
        "final": round(capital, 2),
        "avg_win": round(wins["pnl_usd"].mean(), 2) if len(wins) > 0 else 0,
        "avg_loss": round(losses["pnl_usd"].mean(), 2) if len(losses) > 0 else 0,
        "max_win": round(tdf["pnl_usd"].max(), 2),
        "max_loss": round(tdf["pnl_usd"].min(), 2),
        "profit_factor": round(pf, 2),
        "max_drawdown": round(max_dd, 1),
        "sharpe": round(sharpe, 2),
        "trades_per_day": round(trades_per_day, 1),
        "exit_reasons": tdf["reason"].value_counts().to_dict(),
        "avg_bars_held": round(tdf["bars_held"].mean(), 1) if "bars_held" in tdf.columns else 0,
        "longs": len(tdf[tdf["side"] == "LONG"]),
        "shorts": len(tdf[tdf["side"] == "SHORT"]),
    }

    return {"stats": stats, "trades": trades, "equity": eq_s}


def calculate_position_size(capital, price, capital_pct=3.0, leverage=100, ct_val=0.1):
    if capital <= 0 or price <= 0:
        return 0.0
    margin = capital * capital_pct / 100.0
    position_value = margin * leverage
    eth_amount = position_value / price
    contracts = max(1, round(eth_amount / ct_val))
    return contracts * ct_val


# ── Main ──────────────────────────────────────────────────────────


def main():
    print("=" * 80)
    print("  Short-Term Strategy Backtest (3m)")
    print("  ETH-USDT-SWAP | EMA50 + RSI(7) + ATR Filter + Chandelier Exit")
    print("=" * 80)

    df = fetch_3m_candles(90)
    if len(df) == 0:
        print("No data available")
        return

    print(f"\n  Data: {len(df)} candles, {df.index[0]} to {df.index[-1]}")
    print(f"  Duration: {(df.index[-1] - df.index[0]).days} days\n")

    print("--- Default Config ---")
    result = run_shortterm_backtest(df, ST_CONFIG, silent=True)
    s = result["stats"]
    print(f"  Trades: {s['total_trades']} ({s.get('trades_per_day', 0):.1f}/day)")
    print(f"  Return: {s['total_return']:+.1f}%")
    print(f"  Max DD: {s['max_drawdown']:.1f}%")
    print(f"  Win Rate: {s['win_rate']:.1f}%")
    print(f"  PF: {s['profit_factor']:.2f}")
    print(f"  Sharpe: {s['sharpe']:.2f}")
    print(f"  Avg Win: ${s['avg_win']:+.2f}  Avg Loss: ${s['avg_loss']:+.2f}")
    print(f"  Avg Bars Held: {s.get('avg_bars_held', 0):.1f}")
    print(f"  Exit Reasons: {s['exit_reasons']}")
    print(f"  Final: ${s['final']:,.2f}")

    print("\n" + "=" * 80)
    print("  PARAMETER SWEEP")
    print("=" * 80)

    best_sharpe = -999
    best_config = None

    print("\n--- RSI Period Sweep ---")
    for rsi_len in [5, 7, 9, 12]:
        for oversold, overbought in [(30, 70), (35, 65), (40, 60)]:
            cfg = ST_CONFIG.copy()
            cfg["rsi_length"] = rsi_len
            cfg["rsi_oversold"] = oversold
            cfg["rsi_overbought"] = overbought
            result = run_shortterm_backtest(df, cfg, silent=True)
            s = result["stats"]
            if s["total_trades"] > 10:
                print(f"  RSI({rsi_len}) OS={oversold} OB={overbought}: "
                      f"Trades={s['total_trades']:4d} ({s.get('trades_per_day',0):.1f}/day) "
                      f"Ret={s['total_return']:+7.1f}% DD={s['max_drawdown']:5.1f}% "
                      f"WR={s['win_rate']:5.1f}% PF={s['profit_factor']:5.2f} Sharpe={s['sharpe']:5.2f}")
                if s["sharpe"] > best_sharpe:
                    best_sharpe = s["sharpe"]
                    best_config = cfg.copy()

    print("\n--- TP/SL Ratio Sweep ---")
    for tp_mult in [1.0, 1.5, 2.0, 2.5]:
        for sl_mult in [0.5, 0.8, 1.0, 1.2]:
            cfg = ST_CONFIG.copy()
            cfg["tp_atr_mult"] = tp_mult
            cfg["sl_atr_mult"] = sl_mult
            result = run_shortterm_backtest(df, cfg, silent=True)
            s = result["stats"]
            if s["total_trades"] > 10:
                print(f"  TP={tp_mult}x SL={sl_mult}x ATR: "
                      f"Trades={s['total_trades']:4d} ({s.get('trades_per_day',0):.1f}/day) "
                      f"Ret={s['total_return']:+7.1f}% DD={s['max_drawdown']:5.1f}% "
                      f"WR={s['win_rate']:5.1f}% PF={s['profit_factor']:5.2f} Sharpe={s['sharpe']:5.2f}")
                if s["sharpe"] > best_sharpe:
                    best_sharpe = s["sharpe"]
                    best_config = cfg.copy()

    print("\n--- Max Hold Sweep ---")
    for max_hold in [5, 10, 15, 20, 30]:
        cfg = ST_CONFIG.copy()
        cfg["max_hold_bars"] = max_hold
        result = run_shortterm_backtest(df, cfg, silent=True)
        s = result["stats"]
        if s["total_trades"] > 10:
            print(f"  MaxHold={max_hold} bars ({max_hold*3}min): "
                  f"Trades={s['total_trades']:4d} ({s.get('trades_per_day',0):.1f}/day) "
                  f"Ret={s['total_return']:+7.1f}% DD={s['max_drawdown']:5.1f}% "
                  f"WR={s['win_rate']:5.1f}% PF={s['profit_factor']:5.2f} Sharpe={s['sharpe']:5.2f}")
            if s["sharpe"] > best_sharpe:
                best_sharpe = s["sharpe"]
                best_config = cfg.copy()

    if best_config:
        print("\n" + "=" * 80)
        print("  BEST CONFIG")
        print("=" * 80)
        result = run_shortterm_backtest(df, best_config, silent=True)
        s = result["stats"]
        print(f"  Config: RSI({best_config['rsi_length']}) OS={best_config['rsi_oversold']} OB={best_config['rsi_overbought']}")
        print(f"          TP={best_config['tp_atr_mult']}x SL={best_config['sl_atr_mult']}x ATR")
        print(f"          MaxHold={best_config['max_hold_bars']} bars ({best_config['max_hold_bars']*3}min)")
        print(f"  Trades: {s['total_trades']} ({s.get('trades_per_day',0):.1f}/day)")
        print(f"  Return: {s['total_return']:+.1f}%")
        print(f"  Max DD: {s['max_drawdown']:.1f}%")
        print(f"  Win Rate: {s['win_rate']:.1f}%")
        print(f"  PF: {s['profit_factor']:.2f}")
        print(f"  Sharpe: {s['sharpe']:.2f}")
        print(f"  Avg Win: ${s['avg_win']:+.2f}  Avg Loss: ${s['avg_loss']:+.2f}")
        print(f"  Exit Reasons: {s['exit_reasons']}")
        print(f"  Final: ${s['final']:,.2f}")

    print("=" * 80)


if __name__ == "__main__":
    main()
