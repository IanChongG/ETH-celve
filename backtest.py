"""
Backtest: Supertrend + DEMA Tunnel on OKX ETH-USDT-SWAP 15m
Uses OKX history-candles API for full year of data.
"""

import time
import requests
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Callable
from loguru import logger

from bot.indicators import compute_all_indicators
from bot.position_sizing import calculate_position_size
from bot.strategy import (
    evaluate_entry_conditions,
    evaluate_exit_conditions,
    check_stop_loss_hit,
    _get_st_cols,
)

CONFIG = {
    "indicators": {
        "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
        "dema_short": {"length": 144},
        "dema_long": {"length": 169},
    },
    "risk": {
        "min_stop_distance_pct": 0.0050,
        "vol_multiplier": 0.75,
        "candle_strength": 0.60,
        "adx_threshold": 0,
        "capital_pct": 3.0,
        "max_hold_bars": 140,
    },
}

SYMBOL = "ETH-USDT-SWAP"

# Position sizing: 3% capital as margin × 100x leverage
CAPITAL_PCT = 3  # % of capital used as margin
LEVERAGE = 100  # leverage multiplier
INITIAL_CAPITAL = 5000.0
MAKER_FEE = 0.0002  # 0.02% maker fee for limit fills
TAKER_FEE = 0.0005  # 0.05% taker fee for market fills
MAINTENANCE_MARGIN_RATE = 0.005  # 0.5% MMR for cross-margin liquidation
INDICATOR_WARMUP_BARS = 200  # bars to skip for indicator warmup

API_URL = "https://www.okx.com/api/v5/market/history-candles"
CACHE_FILE = str(Path(__file__).resolve().parent / "data" / "eth_15m_1year.csv")
# ── Data Fetching ─────────────────────────────────────────────────


def fetch_or_load_candles(days: int) -> pd.DataFrame:
    """Load from CSV cache or fetch from OKX."""
    import os

    if os.path.exists(CACHE_FILE):
        logger.info("Loading cached data from {}", CACHE_FILE)
        df = pd.read_csv(CACHE_FILE, index_col=0, parse_dates=True)
        logger.info("  {} candles, {} to {}", len(df), df.index[0], df.index[-1])
        return df
    return fetch_all_candles(days)


def fetch_all_candles(days: int) -> pd.DataFrame:
    """Fetch 15m candles using history-candles. after=older data before TS."""
    limit = 100
    all_rows = {}

    end_time = datetime.now(timezone.utc).replace(tzinfo=None)
    start_target = end_time - timedelta(days=days)
    start_ms = int(start_target.timestamp() * 1000)
    after_ms = int(end_time.timestamp() * 1000)

    logger.info("Fetching {} days of 15m data from OKX...", days)
    logger.info("Target: {} to {}", start_target.isoformat(), end_time.isoformat())

    for batch in range(500):
        params = {
            "instId": SYMBOL,
            "bar": "15m",
            "limit": limit,
            "after": str(after_ms),
        }

        for attempt in range(3):
            try:
                resp = requests.get(API_URL, params=params, timeout=30)
                data = resp.json()
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(1)

        if data.get("code") != "0":
            logger.error(
                "  Batch {}: error {} {}", batch + 1, data.get("code"), data.get("msg")
            )
            break

        candles = data["data"]
        if not candles:
            logger.info("  Batch {}: no data", batch + 1)
            break

        added = 0
        newest = 0
        oldest = float("inf")
        for c in candles:
            ts = int(c[0])
            newest = max(newest, ts)
            oldest = min(oldest, ts)
            if ts not in all_rows:
                all_rows[ts] = c
                added += 1

        if batch == 0 or batch <= 5 or batch % 50 == 0:
            logger.info(
                "  Batch {}: +{} new, range: {} -> {}, total={}",
                batch + 1,
                added,
                datetime.fromtimestamp(oldest / 1000).isoformat(),
                datetime.fromtimestamp(newest / 1000).isoformat(),
                len(all_rows),
            )

        if oldest <= start_ms:
            logger.info("  Reached target start date.")
            break

        # after = oldest candle's ts → get data before it (older)
        after_ms = oldest
        time.sleep(0.05)

    rows = sorted(all_rows.values(), key=lambda r: int(r[0]))
    df = pd.DataFrame(
        [[int(r[0]), r[1], r[2], r[3], r[4], r[5]] for r in rows],
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)

    # Save to cache
    df.to_csv(CACHE_FILE)
    logger.info("  Saved to {}", CACHE_FILE)
    logger.info("  Final: {} candles, {} to {}", len(df), df.index[0], df.index[-1])
    return df


# ── Backtest Engine ───────────────────────────────────────────────


def apply_slippage(
    price: float, side: str, slippage_pct: float, is_entry: bool
) -> float:
    """Apply slippage to execution price.

    LONG entry = BUY  -> price * (1 + slippage)
    LONG exit  = SELL -> price * (1 - slippage)
    SHORT entry = SELL -> price * (1 - slippage)
    SHORT exit  = BUY  -> price * (1 + slippage)
    """
    if slippage_pct <= 0:
        return price
    if side == "LONG":
        return price * (1 + slippage_pct) if is_entry else price * (1 - slippage_pct)
    else:
        return price * (1 - slippage_pct) if is_entry else price * (1 + slippage_pct)


def run_backtest(
    df: pd.DataFrame,
    config: dict,
    capital_pct: float = 5.0,
    leverage: int = 100,
    initial_capital: float = 5000.0,
    silent: bool = False,
    progress_cb: Callable[[int, int], None] | None = None,
    slippage_pct: float = 0.0,
    fee_pct: float = TAKER_FEE,
    atr_trailing_stop: bool = False,
    atr_trailing_mult: float = 3.0,
    atr_initial_mult: float = 0.0,
    atr_period: int = 14,
    partial_tp_atr: float = 0.0,
    partial_tp_pct: float = 0.5,
    vol_adaptive_sizing: bool = False,
    vol_adaptive_base_pct: float = 5.0,
    max_hold_bars: int = 0,
    consecutive_loss_limit: int = 0,
    dual_st_confirmation: bool = False,
    dual_st_period: int = 14,
    dual_st_mult: float = 3.0,
) -> dict:
    """Run backtest on given DataFrame with configurable parameters.

    Args:
        df: OHLCV DataFrame with datetime index
        config: Strategy config dict (indicators, risk)
        capital_pct: % of capital used as margin per trade
        leverage: Leverage multiplier
        initial_capital: Starting capital in USD
        silent: Suppress print output
        progress_cb: Optional callback(current_bar, total_bars) for progress
        slippage_pct: Slippage as decimal (e.g. 0.0005 = 0.05%)

    Returns:
        dict with keys: stats, trades (list), equity (pd.Series)
        stats includes: total_trades, win_rate, total_return, max_drawdown,
                       sharpe, profit_factor, monthly, exit_reasons, etc.
    """
    if not silent:
        logger.info("Computing indicators...")
    df = compute_all_indicators(df, config)
    if not silent:
        logger.info(
            "Running backtest (cross margin, {}% capital, {}x leverage)...",
            capital_pct,
            leverage,
        )

    position = None
    trades = []
    capital = initial_capital
    initial = capital
    total_liquidations = 0
    equity_vals = [capital]
    equity_times = [df.index[0]]

    start_i = INDICATOR_WARMUP_BARS
    total_bars = len(df) - start_i
    st_val_col, st_dir_col = _get_st_cols(config)  # compute once outside loop

    # Pre-compute ATR for trailing stop / partial TP if needed
    atr_series = None
    if atr_trailing_stop or atr_initial_mult > 0 or partial_tp_atr > 0 or vol_adaptive_sizing:
        from bot.indicators import _compute_atr
        atr_series = _compute_atr(df, atr_period)

    # Pre-compute ATR ratio for vol-adaptive sizing
    atr_ratio_series = None
    if vol_adaptive_sizing and atr_series is not None:
        atr_sma = atr_series.rolling(100).mean()
        atr_ratio_series = atr_series / atr_sma

    # Pre-compute dual Supertrend for confirmation
    dual_st_dir = None
    if dual_st_confirmation:
        from bot.indicators import compute_supertrend
        dual_st = compute_supertrend(df, dual_st_period, dual_st_mult)
        dual_st_dir_col = [c for c in dual_st.columns if c.startswith("SUPERTd_")][0]
        dual_st_dir = dual_st[dual_st_dir_col]

    # Consecutive loss tracking
    consecutive_losses = 0

    for i in range(start_i, len(df)):
        bar = df.iloc[i]
        required = ["close", "tunnel_up", "tunnel_dn", st_dir_col]
        if not all(k in bar.index and not pd.isna(bar[k]) for k in required):
            continue

        t = df.index[i]
        current_bar = i - start_i

        if position is None:
            # Consecutive loss circuit breaker
            if consecutive_loss_limit > 0 and consecutive_losses >= consecutive_loss_limit:
                continue

            sig = evaluate_entry_conditions(df, i, config)
            if sig:
                # Dual Supertrend confirmation
                if dual_st_confirmation and dual_st_dir is not None:
                    dual_dir = int(dual_st_dir.iloc[i]) if not pd.isna(dual_st_dir.iloc[i]) else 0
                    if sig.side == "LONG" and dual_dir != 1:
                        continue
                    if sig.side == "SHORT" and dual_dir != -1:
                        continue

                raw_entry = float(bar["close"])
                entry_price = apply_slippage(
                    raw_entry, sig.side, slippage_pct, is_entry=True
                )

                # Volatility-adaptive position sizing
                if vol_adaptive_sizing and atr_ratio_series is not None:
                    ratio = float(atr_ratio_series.iloc[i]) if not pd.isna(atr_ratio_series.iloc[i]) else 1.0
                    adj_pct = vol_adaptive_base_pct / max(ratio, 0.5)
                    adj_pct = min(adj_pct, 10.0)
                    adj_pct = max(adj_pct, 2.0)
                    pos_size = calculate_position_size(
                        capital, entry_price, adj_pct, leverage
                    )
                else:
                    pos_size = calculate_position_size(
                        capital, entry_price, capital_pct, leverage
                    )
                if pos_size <= 0:
                    continue  # skip: no capital, invalid price, or zero size

                pos_value = pos_size * entry_price
                mmr = MAINTENANCE_MARGIN_RATE
                if sig.side == "LONG":
                    liq_price = (pos_value - capital) / (pos_size * (1 - mmr))
                else:
                    liq_price = (pos_value + capital) / (pos_size * (1 + mmr))

                # Use ATR-based initial stop if configured, else strategy stop
                if atr_initial_mult > 0 and atr_series is not None:
                    atr_val = float(atr_series.iloc[i])
                    if sig.side == "LONG":
                        init_sl = entry_price - atr_initial_mult * atr_val
                    else:
                        init_sl = entry_price + atr_initial_mult * atr_val
                else:
                    init_sl = sig.stop_loss_price

                position = {
                    "side": sig.side,
                    "entry_idx": i,
                    "entry_price": entry_price,
                    "sl": init_sl,
                    "liq_price": liq_price,
                    "pos_size": pos_size,
                    "entry_time": str(t),
                    "max_price": entry_price,  # for trailing stop tracking
                    "min_price": entry_price,
                    "partial_tp_taken": False,
                }
        else:
            entry_i = position["entry_idx"]
            sl = position["sl"]
            side = position["side"]
            pos_size = position["pos_size"]
            liq = position["liq_price"]
            exit_price = None
            exit_reason = ""

            if side == "LONG":
                liq_hit = float(bar["low"]) <= liq
            else:
                liq_hit = float(bar["high"]) >= liq

            if liq_hit:
                exit_price = liq
                exit_reason = "LIQUIDATION"
                total_liquidations += 1
            elif max_hold_bars > 0 and (i - entry_i) >= max_hold_bars:
                # Time-based exit: close if held too long
                exit_price = apply_slippage(
                    float(bar["close"]), side, slippage_pct, is_entry=False
                )
                exit_reason = "MAX_HOLD"
            elif check_stop_loss_hit(df, entry_i, i, side, sl):
                exit_price = apply_slippage(sl, side, slippage_pct, is_entry=False)
                exit_reason = "STOP_LOSS"
            else:
                # Partial take-profit: close partial_tp_pct at partial_tp_atr * ATR profit
                if partial_tp_atr > 0 and not position.get("partial_tp_taken", False) and atr_series is not None:
                    atr_val = float(atr_series.iloc[i])
                    if side == "LONG":
                        tp_price = position["entry_price"] + partial_tp_atr * atr_val
                        if float(bar["high"]) >= tp_price:
                            # Take partial profit
                            partial_size = pos_size * partial_tp_pct
                            remaining_size = pos_size - partial_size
                            partial_exit = apply_slippage(tp_price, side, slippage_pct, is_entry=False)
                            partial_pnl_pct = (partial_exit - position["entry_price"]) / position["entry_price"]
                            partial_pnl = partial_pnl_pct * partial_size * position["entry_price"]
                            partial_fee = partial_size * position["entry_price"] * fee_pct + partial_size * partial_exit * fee_pct
                            partial_pnl -= partial_fee
                            capital += partial_pnl
                            trades.append({
                                "entry_time": position["entry_time"],
                                "exit_time": str(t),
                                "side": side,
                                "entry_price": position["entry_price"],
                                "exit_price": partial_exit,
                                "sl": sl,
                                "pos_size": round(partial_size, 4),
                                "reason": "PARTIAL_TP",
                                "pnl_usd": round(partial_pnl, 2),
                            })
                            position["pos_size"] = remaining_size
                            position["partial_tp_taken"] = True
                            # Tighten stop to breakeven after partial TP
                            position["sl"] = position["entry_price"]
                            sl = position["entry_price"]
                    else:
                        tp_price = position["entry_price"] - partial_tp_atr * atr_val
                        if float(bar["low"]) <= tp_price:
                            partial_size = pos_size * partial_tp_pct
                            remaining_size = pos_size - partial_size
                            partial_exit = apply_slippage(tp_price, side, slippage_pct, is_entry=False)
                            partial_pnl_pct = (position["entry_price"] - partial_exit) / position["entry_price"]
                            partial_pnl = partial_pnl_pct * partial_size * position["entry_price"]
                            partial_fee = partial_size * position["entry_price"] * fee_pct + partial_size * partial_exit * fee_pct
                            partial_pnl -= partial_fee
                            capital += partial_pnl
                            trades.append({
                                "entry_time": position["entry_time"],
                                "exit_time": str(t),
                                "side": side,
                                "entry_price": position["entry_price"],
                                "exit_price": partial_exit,
                                "sl": sl,
                                "pos_size": round(partial_size, 4),
                                "reason": "PARTIAL_TP",
                                "pnl_usd": round(partial_pnl, 2),
                            })
                            position["pos_size"] = remaining_size
                            position["partial_tp_taken"] = True
                            position["sl"] = position["entry_price"]
                            sl = position["entry_price"]
                # Update ATR trailing stop if enabled
                if atr_trailing_stop and atr_series is not None:
                    atr_val = float(atr_series.iloc[i])
                    if side == "LONG":
                        position["max_price"] = max(position["max_price"], float(bar["high"]))
                        trailing_sl = position["max_price"] - atr_trailing_mult * atr_val
                        if trailing_sl > sl:
                            position["sl"] = trailing_sl
                            sl = trailing_sl
                        if float(bar["low"]) <= sl:
                            exit_price = apply_slippage(sl, side, slippage_pct, is_entry=False)
                            exit_reason = "TRAILING_STOP"
                    else:
                        position["min_price"] = min(position["min_price"], float(bar["low"]))
                        trailing_sl = position["min_price"] + atr_trailing_mult * atr_val
                        if trailing_sl < sl:
                            position["sl"] = trailing_sl
                            sl = trailing_sl
                        if float(bar["high"]) >= sl:
                            exit_price = apply_slippage(sl, side, slippage_pct, is_entry=False)
                            exit_reason = "TRAILING_STOP"

                # If trailing stop didn't trigger and not using trailing-only exit
                if exit_price is None and not atr_trailing_stop:
                    es = evaluate_exit_conditions(df, i, side, config)
                    if es:
                        exit_price = apply_slippage(
                            float(bar["close"]), side, slippage_pct, is_entry=False
                        )
                        exit_reason = es.reason

            if exit_price is not None:
                if side == "LONG":
                    pnl_pct = (exit_price - position["entry_price"]) / position[
                        "entry_price"
                    ]
                else:
                    pnl_pct = (position["entry_price"] - exit_price) / position[
                        "entry_price"
                    ]

                pnl = pnl_pct * pos_size * position["entry_price"]
                # Deduct trading fees (entry + exit)
                entry_fee = pos_size * position["entry_price"] * fee_pct
                exit_fee = pos_size * exit_price * fee_pct
                pnl -= entry_fee + exit_fee
                capital += pnl

                trades.append(
                    {
                        "entry_time": position["entry_time"],
                        "exit_time": str(t),
                        "side": side,
                        "entry_price": position["entry_price"],
                        "exit_price": exit_price,
                        "sl": sl,
                        "pos_size": round(pos_size, 4),
                        "reason": exit_reason,
                        "pnl_usd": round(pnl, 2),
                    }
                )
                # Track consecutive losses
                if pnl <= 0:
                    consecutive_losses += 1
                else:
                    consecutive_losses = 0
                position = None

        if i % 4 == 0:  # sample every hour (4 x 15m bars)
            equity_vals.append(capital)
            equity_times.append(t)

        if progress_cb and current_bar % 50 == 0:
            progress_cb(current_bar, total_bars)

    # Close open position at end
    if position:
        last = apply_slippage(
            float(df.iloc[-1]["close"]), position["side"], slippage_pct, is_entry=False
        )
        side = position["side"]
        pos_size = position["pos_size"]
        if side == "LONG":
            pnl = (last - position["entry_price"]) * pos_size
        else:
            pnl = (position["entry_price"] - last) * pos_size
        # Deduct fees for end-of-data close
        entry_fee = pos_size * position["entry_price"] * fee_pct
        exit_fee = pos_size * last * fee_pct
        pnl -= entry_fee + exit_fee
        capital += pnl
        trades.append(
            {
                "entry_time": position["entry_time"],
                "exit_time": str(df.index[-1]),
                "side": side,
                "entry_price": position["entry_price"],
                "exit_price": last,
                "sl": position["sl"],
                "pos_size": round(pos_size, 4),
                "reason": "END_OF_DATA",
                "pnl_usd": round(pnl, 2),
            }
        )

    equity_vals.append(capital)
    equity_times.append(df.index[-1])
    eq_s = pd.Series(equity_vals, index=equity_times)

    if progress_cb:
        progress_cb(total_bars, total_bars)

    # ── Stats ──
    tdf = pd.DataFrame(trades)
    if len(tdf) == 0:
        return {"stats": {"total_trades": 0}, "trades": [], "equity": eq_s}

    wins = tdf[tdf["pnl_usd"] > 0]
    losses = tdf[tdf["pnl_usd"] <= 0]

    peak = eq_s.cummax()
    max_dd = ((eq_s - peak) / peak * 100).min()

    # Sharpe ratio: annualize by trades-per-year (not bars-per-year)
    rets = np.array(tdf["pnl_usd"].values, dtype=float)
    rets_std = float(np.std(rets))
    backtest_days = max((df.index[-1] - df.index[start_i]).days, 1)
    trades_per_year = len(tdf) / backtest_days * 365
    sharpe = (
        (float(np.mean(rets)) / rets_std) * np.sqrt(trades_per_year)
        if rets_std > 0
        else 0.0
    )

    tw = wins["pnl_usd"].sum()
    tl = abs(losses["pnl_usd"].sum())
    pf = tw / tl if tl > 0 else float("inf")

    # Monthly PnL
    tdf["exit_dt"] = pd.to_datetime(tdf["exit_time"])
    tdf["month"] = tdf["exit_dt"].dt.to_period("M")
    monthly = tdf.groupby("month")["pnl_usd"].sum()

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
        "exit_reasons": tdf["reason"].value_counts().to_dict(),
        "longs": len(tdf[tdf["side"] == "LONG"]),
        "shorts": len(tdf[tdf["side"] == "SHORT"]),
        "liquidations": total_liquidations,
        "monthly": monthly,
    }

    return {"stats": stats, "trades": trades, "equity": eq_s}


# ── Main ──────────────────────────────────────────────────────────


def main():
    max_hold = CONFIG["risk"].get("max_hold_bars", 0)
    print("=" * 70)
    print("  Supertrend + DEMA Tunnel — 1-Year Backtest (with Slippage)")
    print(
        f"  {SYMBOL} | 15m | {CAPITAL_PCT}% margin x{LEVERAGE}x | ${INITIAL_CAPITAL:,} initial"
    )
    print(f"  Config: ST(8,4.0) DEMA(144/169) vol=0.75 str=0.6 max_hold={max_hold}")
    print("=" * 70 + "\n")

    df = fetch_or_load_candles(365)

    slippage_levels = [
        0.0,
        0.0001,
        0.0003,
        0.0005,
        0.001,
    ]  # 0%, 0.01%, 0.03%, 0.05%, 0.1%
    all_stats = []

    for sl in slippage_levels:
        label = f"{sl * 100:.2f}%" if sl > 0 else "0%"
        print(f"--- Slippage: {label} ---")
        result = run_backtest(
            df,
            CONFIG,
            capital_pct=CAPITAL_PCT,
            leverage=LEVERAGE,
            initial_capital=INITIAL_CAPITAL,
            slippage_pct=sl,
            silent=True,
        )
        stats = result["stats"]
        all_stats.append((sl, stats))
        print(
            f"  Return={stats['total_return']:+.1f}%  DD={stats['max_drawdown']:.1f}%  "
            f"Sharpe={stats['sharpe']:.2f}  WR={stats['win_rate']:.1f}%  "
            f"Trades={stats['total_trades']}  Final=${stats['final']:,.2f}\n"
        )

    # Comparison table
    print("=" * 70)
    print("  SLIPPAGE COMPARISON")
    print("=" * 70)
    print(
        f"  {'Slippage':<10} {'Return%':<10} {'Final$':<12} {'MaxDD%':<8} "
        f"{'Sharpe':<8} {'WR%':<7} {'Trades':<7} {'Liq':<5}"
    )
    print("  " + "-" * 65)
    for sl, s in all_stats:
        label = f"{sl * 100:.2f}%"
        print(
            f"  {label:<10} {s['total_return']:<+10.1f} ${s['final']:<11,.2f} "
            f"{s['max_drawdown']:<8.1f} {s['sharpe']:<8.2f} {s['win_rate']:<7.1f} "
            f"{s['total_trades']:<7} {s['liquidations']:<5}"
        )

    # Monthly detail for 0.03% slippage (realistic)
    print(f"\n{'=' * 70}")
    print("  Monthly PnL (0.03% slippage)")
    print("=" * 70)
    mid = all_stats[2][1]  # 0.03%
    monthly = mid.get("monthly", {})
    if hasattr(monthly, "items"):
        for m, v in monthly.items():
            print(f"    {m}: ${v:+,.2f}")
    print("=" * 70)

    # ── Optimized Strategy (Max Hold + Lower Capital) ──────────────
    OPTIMIZED_CONFIG = {
        "indicators": {
            "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
            "dema_short": {"length": 144},
            "dema_long": {"length": 169},
        },
        "risk": {
            "min_stop_distance_pct": 0.0050,
            "vol_multiplier": 0.75,
            "candle_strength": 0.60,
            "adx_threshold": 0,
            "capital_pct": 3.0,
            "max_hold_bars": 140,
        },
    }

    print(f"\n{'=' * 70}")
    print("  OPTIMIZED: Max Hold=140 bars (35h) + Capital=3%")
    print("=" * 70)

    opt_result = run_backtest(
        df,
        OPTIMIZED_CONFIG,
        capital_pct=3.0,
        leverage=LEVERAGE,
        initial_capital=INITIAL_CAPITAL,
        slippage_pct=0.0003,
        silent=True,
        max_hold_bars=140,
    )
    opt = opt_result["stats"]
    opt_trades = opt_result["trades"]
    opt_backtest_days = max(
        (df.index[-1] - df.index[INDICATOR_WARMUP_BARS]).days, 1
    )
    opt_tpd = len(opt_trades) / max(opt_backtest_days, 1)

    print(f"  Trades: {opt['total_trades']} ({opt_tpd:.2f}/day)")
    print(f"  Return: {opt['total_return']:+.1f}%")
    print(f"  Max DD: {opt['max_drawdown']:.1f}%")
    print(f"  Sharpe: {opt['sharpe']:.2f}")
    print(f"  Win Rate: {opt['win_rate']:.1f}%")
    print(f"  Profit Factor: {opt['profit_factor']}")
    print(f"  Avg Win: ${opt['avg_win']:+.2f}  Avg Loss: ${opt['avg_loss']:.2f}")
    print(f"  Final: ${opt['final']:,.2f}  (from ${INITIAL_CAPITAL:,.2f})")
    print(f"  Exit Reasons: {opt['exit_reasons']}")
    print(f"  Longs: {opt['longs']}  Shorts: {opt['shorts']}  Liq: {opt['liquidations']}")

    monthly_opt = opt.get("monthly", {})
    if hasattr(monthly_opt, "items"):
        print(f"\n  Monthly PnL (Optimized):")
        for m, v in monthly_opt.items():
            print(f"    {m}: ${v:+,.2f}")

    print("=" * 70)


if __name__ == "__main__":
    main()
