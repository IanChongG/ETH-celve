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

from bot.indicators import compute_all_indicators
from bot.strategy import evaluate_entry_conditions, evaluate_exit_conditions, check_stop_loss_hit, _get_st_cols

CONFIG = {
    "indicators": {
        "supertrend": {"atr_period": 8, "atr_multiplier": 4.0},
        "dema_short": {"length": 144},
        "dema_long": {"length": 169},
    },
    "risk": {
        "min_stop_distance_pct": 0.0032,
        "vol_multiplier": 0.75,
        "candle_strength": 0.60,
    },
}

SYMBOL = "ETH-USDT-SWAP"

# Position sizing: 5% capital as margin × 100x leverage
CAPITAL_PCT = 5      # % of capital used as margin
LEVERAGE = 100         # leverage multiplier
INITIAL_CAPITAL = 5000.0

API_URL = "https://www.okx.com/api/v5/market/history-candles"
CACHE_FILE = str(Path(__file__).resolve().parent / "data" / "eth_15m_1year.csv")
# ── Data Fetching ─────────────────────────────────────────────────

def fetch_or_load_candles(days: int) -> pd.DataFrame:
    """Load from CSV cache or fetch from OKX."""
    import os
    if os.path.exists(CACHE_FILE):
        print(f"Loading cached data from {CACHE_FILE}...")
        df = pd.read_csv(CACHE_FILE, index_col=0, parse_dates=True)
        print(f"  {len(df)} candles, {df.index[0]} to {df.index[-1]}\n")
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

    print(f"Fetching {days} days of 15m data from OKX...")
    print(f"Target: {start_target.isoformat()} to {end_time.isoformat()}")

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
            except Exception as e:
                if attempt == 2:
                    raise
                time.sleep(1)

        if data.get("code") != "0":
            print(f"  Batch {batch+1}: error {data.get('code')} {data.get('msg')}")
            break

        candles = data["data"]
        if not candles:
            print(f"  Batch {batch+1}: no data")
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
            print(f"  Batch {batch+1}: +{added} new, range: "
                  f"{datetime.fromtimestamp(oldest/1000).isoformat()} -> "
                  f"{datetime.fromtimestamp(newest/1000).isoformat()}, "
                  f"total={len(all_rows)}")

        if oldest <= start_ms:
            print("  Reached target start date.")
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
    print(f"  Saved to {CACHE_FILE}")
    print(f"  Final: {len(df)} candles, {df.index[0]} to {df.index[-1]}\n")
    return df


# ── Backtest Engine ───────────────────────────────────────────────

def apply_slippage(price: float, side: str, slippage_pct: float, is_entry: bool) -> float:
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
    progress_cb=None,
    slippage_pct: float = 0.0,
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
        print("Computing indicators...")
    df = compute_all_indicators(df, config)
    if not silent:
        print(f"Running backtest (cross margin, {capital_pct}% capital, {leverage}x leverage)...\n")

    position = None
    trades = []
    capital = initial_capital
    initial = capital
    total_liquidations = 0
    equity_vals = [capital]
    equity_times = [df.index[0]]

    start_i = 200
    total_bars = len(df) - start_i
    st_val_col, st_dir_col = _get_st_cols(config)  # compute once outside loop

    for i in range(start_i, len(df)):
        bar = df.iloc[i]
        required = ["close", "tunnel_up", "tunnel_dn", st_dir_col]
        if not all(k in bar.index and not pd.isna(bar[k]) for k in required):
            continue

        t = df.index[i]
        current_bar = i - start_i

        if position is None:
            sig = evaluate_entry_conditions(df, i, config)
            if sig:
                raw_entry = float(bar["close"])
                entry_price = apply_slippage(raw_entry, sig.side, slippage_pct, is_entry=True)
                margin = capital * capital_pct / 100
                pos_value = margin * leverage
                pos_size = pos_value / entry_price

                mmr = 0.005
                if sig.side == "LONG":
                    liq_price = (pos_value - capital) / (pos_size * (1 - mmr))
                else:
                    liq_price = (pos_value + capital) / (pos_size * (1 + mmr))

                position = {
                    "side": sig.side,
                    "entry_idx": i,
                    "entry_price": entry_price,
                    "sl": sig.stop_loss_price,
                    "liq_price": liq_price,
                    "pos_size": pos_size,
                    "entry_time": str(t),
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
            elif check_stop_loss_hit(df, entry_i, i, side, sl):
                exit_price = apply_slippage(sl, side, slippage_pct, is_entry=False)
                exit_reason = "STOP_LOSS"
            else:
                es = evaluate_exit_conditions(df, i, side, config)
                if es:
                    exit_price = apply_slippage(float(bar["close"]), side, slippage_pct, is_entry=False)
                    exit_reason = es.reason

            if exit_price is not None:
                if side == "LONG":
                    pnl_pct = (exit_price - position["entry_price"]) / position["entry_price"]
                else:
                    pnl_pct = (position["entry_price"] - exit_price) / position["entry_price"]

                pnl = pnl_pct * pos_size * position["entry_price"]
                capital += pnl

                trades.append({
                    "entry_time": position["entry_time"],
                    "exit_time": str(t),
                    "side": side,
                    "entry_price": position["entry_price"],
                    "exit_price": exit_price,
                    "sl": sl,
                    "pos_size": round(pos_size, 4),
                    "reason": exit_reason,
                    "pnl_usd": round(pnl, 2),
                })
                position = None

        if i % 96 == 0:
            equity_vals.append(capital)
            equity_times.append(t)

        if progress_cb and current_bar % 50 == 0:
            progress_cb(current_bar, total_bars)

    # Close open position at end
    if position:
        last = apply_slippage(float(df.iloc[-1]["close"]), position["side"], slippage_pct, is_entry=False)
        side = position["side"]
        pos_size = position["pos_size"]
        if side == "LONG":
            pnl = (last - position["entry_price"]) * pos_size
        else:
            pnl = (position["entry_price"] - last) * pos_size
        capital += pnl
        trades.append({
            "entry_time": position["entry_time"], "exit_time": str(df.index[-1]),
            "side": side, "entry_price": position["entry_price"],
            "exit_price": last, "sl": position["sl"],
            "pos_size": round(pos_size, 4), "reason": "END_OF_DATA", "pnl_usd": round(pnl, 2),
        })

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

    rets = tdf["pnl_usd"].values
    # Annualize by time: 15m bars, sqrt(365 * 24 * 4) = sqrt(35040)
    sharpe = (np.mean(rets) / np.std(rets)) * np.sqrt(365 * 24 * 4) if np.std(rets) > 0 else 0

    tw = wins["pnl_usd"].sum()
    tl = abs(losses["pnl_usd"].sum())
    pf = tw / tl if tl > 0 else float("inf")

    # Monthly PnL
    tdf["exit_dt"] = pd.to_datetime(tdf["exit_time"])
    tdf["month"] = tdf["exit_dt"].dt.to_period("M")
    monthly = tdf.groupby("month")["pnl_usd"].sum()

    stats = {
        "total_trades": len(tdf),
        "winning": len(wins), "losing": len(losses),
        "win_rate": round(len(wins) / len(tdf) * 100, 1),
        "total_pnl": round(tdf["pnl_usd"].sum(), 2),
        "total_return": round((capital - initial) / initial * 100, 2),
        "initial": initial, "final": round(capital, 2),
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
    print("=" * 70)
    print("  Supertrend + DEMA Tunnel — 1-Year Backtest (with Slippage)")
    print(f"  {SYMBOL} | 15m | {CAPITAL_PCT}% margin x{LEVERAGE}x | ${INITIAL_CAPITAL:,} initial")
    print(f"  Config: ST(8,4.0) DEMA(144/169) vol=0.75 str=0.6")
    print("=" * 70 + "\n")

    df = fetch_or_load_candles(365)

    slippage_levels = [0.0, 0.0001, 0.0003, 0.0005, 0.001]  # 0%, 0.01%, 0.03%, 0.05%, 0.1%
    all_stats = []

    for sl in slippage_levels:
        label = f"{sl*100:.2f}%" if sl > 0 else "0%"
        print(f"--- Slippage: {label} ---")
        result = run_backtest(
            df, CONFIG,
            capital_pct=CAPITAL_PCT, leverage=LEVERAGE,
            initial_capital=INITIAL_CAPITAL,
            slippage_pct=sl, silent=True,
        )
        stats = result["stats"]
        all_stats.append((sl, stats))
        print(f"  Return={stats['total_return']:+.1f}%  DD={stats['max_drawdown']:.1f}%  "
              f"Sharpe={stats['sharpe']:.2f}  WR={stats['win_rate']:.1f}%  "
              f"Trades={stats['total_trades']}  Final=${stats['final']:,.2f}\n")

    # Comparison table
    print("=" * 70)
    print("  SLIPPAGE COMPARISON")
    print("=" * 70)
    print(f"  {'Slippage':<10} {'Return%':<10} {'Final$':<12} {'MaxDD%':<8} "
          f"{'Sharpe':<8} {'WR%':<7} {'Trades':<7} {'Liq':<5}")
    print("  " + "-" * 65)
    for sl, s in all_stats:
        label = f"{sl*100:.2f}%"
        print(f"  {label:<10} {s['total_return']:<+10.1f} ${s['final']:<11,.2f} "
              f"{s['max_drawdown']:<8.1f} {s['sharpe']:<8.2f} {s['win_rate']:<7.1f} "
              f"{s['total_trades']:<7} {s['liquidations']:<5}")

    # Monthly detail for 0.03% slippage (realistic)
    print(f"\n{'='*70}")
    print("  Monthly PnL (0.03% slippage)")
    print("=" * 70)
    mid = all_stats[2][1]  # 0.03%
    monthly = mid.get("monthly", {})
    if hasattr(monthly, "items"):
        for m, v in monthly.items():
            print(f"    {m}: ${v:+,.2f}")
    print("=" * 70)


if __name__ == "__main__":
    main()
