"""Quick optimization sweep: Supertrend-direction exit + ADX filter."""
import numpy as np
import pandas as pd
from backtest import (
    fetch_or_load_candles, CONFIG, apply_slippage, TAKER_FEE,
    run_backtest, INITIAL_CAPITAL, CAPITAL_PCT, LEVERAGE, INDICATOR_WARMUP_BARS,
)
from bot.indicators import compute_all_indicators, _compute_atr
from bot.strategy import evaluate_entry_conditions, check_stop_loss_hit, _get_st_cols
from bot.position_sizing import calculate_position_size

df = fetch_or_load_candles(365)
bt_days = max((df.index[-1] - df.index[INDICATOR_WARMUP_BARS]).days, 1)


def run_st_exit_backtest(df_in, config, slippage_pct=0.0003, fee_pct=TAKER_FEE):
    """Backtest with Supertrend direction flip as exit."""
    df = compute_all_indicators(df_in.copy(), config)
    st_val_col, st_dir_col = _get_st_cols(config)

    position = None
    trades = []
    capital = 5000.0
    initial = capital
    total_liquidations = 0
    start_i = INDICATOR_WARMUP_BARS

    for i in range(start_i, len(df)):
        bar = df.iloc[i]
        required = ["close", "tunnel_up", "tunnel_dn", st_dir_col]
        if not all(k in bar.index and not pd.isna(bar[k]) for k in required):
            continue

        if position is None:
            sig = evaluate_entry_conditions(df, i, config)
            if sig:
                raw_entry = float(bar["close"])
                entry_price = apply_slippage(raw_entry, sig.side, slippage_pct, is_entry=True)
                pos_size = calculate_position_size(capital, entry_price)
                if pos_size <= 0:
                    continue
                pos_value = pos_size * entry_price
                mmr = 0.005
                if sig.side == "LONG":
                    liq_price = (pos_value - capital) / (pos_size * (1 - mmr))
                else:
                    liq_price = (pos_value + capital) / (pos_size * (1 + mmr))
                position = {
                    "side": sig.side, "entry_idx": i, "entry_price": entry_price,
                    "sl": sig.stop_loss_price, "liq_price": liq_price,
                    "pos_size": pos_size, "entry_time": str(df.index[i]),
                    "prev_st_dir": int(bar[st_dir_col]),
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
                current_st_dir = int(bar[st_dir_col])
                prev = position["prev_st_dir"]
                if side == "LONG" and current_st_dir == -1 and prev == 1:
                    exit_price = apply_slippage(float(bar["close"]), side, slippage_pct, is_entry=False)
                    exit_reason = "ST_FLIP"
                elif side == "SHORT" and current_st_dir == 1 and prev == -1:
                    exit_price = apply_slippage(float(bar["close"]), side, slippage_pct, is_entry=False)
                    exit_reason = "ST_FLIP"
                else:
                    position["prev_st_dir"] = current_st_dir

            if exit_price is not None:
                if side == "LONG":
                    pnl_pct = (exit_price - position["entry_price"]) / position["entry_price"]
                else:
                    pnl_pct = (position["entry_price"] - exit_price) / position["entry_price"]
                pnl = pnl_pct * pos_size * position["entry_price"]
                entry_fee = pos_size * position["entry_price"] * fee_pct
                exit_fee = pos_size * exit_price * fee_pct
                pnl -= entry_fee + exit_fee
                capital += pnl
                trades.append({
                    "entry_time": position["entry_time"], "exit_time": str(df.index[i]),
                    "side": side, "entry_price": position["entry_price"],
                    "exit_price": exit_price, "sl": sl,
                    "pos_size": round(pos_size, 4), "reason": exit_reason,
                    "pnl_usd": round(pnl, 2),
                })
                position = None

    if position:
        last = apply_slippage(float(df.iloc[-1]["close"]), position["side"], slippage_pct, is_entry=False)
        side = position["side"]
        pos_size = position["pos_size"]
        pnl = ((last - position["entry_price"]) * pos_size) if side == "LONG" else ((position["entry_price"] - last) * pos_size)
        pnl -= pos_size * position["entry_price"] * fee_pct + pos_size * last * fee_pct
        capital += pnl
        trades.append({
            "entry_time": position["entry_time"], "exit_time": str(df.index[-1]),
            "side": side, "entry_price": position["entry_price"],
            "exit_price": last, "sl": position["sl"],
            "pos_size": round(pos_size, 4), "reason": "END_OF_DATA",
            "pnl_usd": round(pnl, 2),
        })

    tdf = pd.DataFrame(trades)
    if len(tdf) == 0:
        return {"stats": {"total_trades": 0}, "trades": []}
    wins = tdf[tdf["pnl_usd"] > 0]
    losses = tdf[tdf["pnl_usd"] <= 0]
    rets = np.array(tdf["pnl_usd"].values, dtype=float)
    rets_std = float(np.std(rets))
    trades_per_year = len(tdf) / bt_days * 365
    sharpe = (float(np.mean(rets)) / rets_std) * np.sqrt(trades_per_year) if rets_std > 0 else 0.0
    tw = wins["pnl_usd"].sum()
    tl = abs(losses["pnl_usd"].sum())
    pf = tw / tl if tl > 0 else float("inf")
    stats = {
        "total_trades": len(tdf), "win_rate": round(len(wins) / len(tdf) * 100, 1),
        "total_return": round((capital - initial) / initial * 100, 2),
        "sharpe": round(sharpe, 2), "profit_factor": round(pf, 2),
        "avg_win": round(wins["pnl_usd"].mean(), 2) if len(wins) > 0 else 0,
        "avg_loss": round(losses["pnl_usd"].mean(), 2) if len(losses) > 0 else 0,
        "final": round(capital, 2),
        "exit_reasons": tdf["reason"].value_counts().to_dict(),
        "longs": len(tdf[tdf["side"] == "LONG"]), "shorts": len(tdf[tdf["side"] == "SHORT"]),
        "liquidations": total_liquidations,
    }
    return {"stats": stats, "trades": trades}


# ── Baseline ──
base = run_backtest(df, CONFIG, capital_pct=CAPITAL_PCT, leverage=LEVERAGE,
                    initial_capital=INITIAL_CAPITAL, slippage_pct=0.0003, silent=True)
bs = base["stats"]
print("=" * 80)
print("BASELINE (Tunnel Exit)")
print(f"  Trades={bs['total_trades']} ({bs['total_trades']/bt_days:.2f}/day) | "
      f"Return={bs['total_return']:+.1f}% | Sharpe={bs['sharpe']:.2f} | "
      f"WR={bs['win_rate']:.1f}% | PF={bs['profit_factor']}")
print(f"  Exits: {bs['exit_reasons']}")
print()

# ── ST-Flip Exit ──
print("=" * 80)
print("OPTIMIZED: Supertrend Flip Exit + ADX Filter")
print("=" * 80)
print(f"{'ADX':<6} {'Trades':<8} {'T/Day':<7} {'Return%':<10} {'Sharpe':<8} {'WR%':<7} {'PF':<6} {'Exits'}")
print("-" * 80)

for adx in [0, 10, 15, 20, 25]:
    cfg = {"indicators": CONFIG["indicators"], "risk": {**CONFIG["risk"], "adx_threshold": adx}}
    result = run_st_exit_backtest(df, cfg)
    s = result["stats"]
    if s["total_trades"] == 0:
        print(f"{adx:<6} {'0':<8} {'0':<7} {'N/A':<10}")
        continue
    tpd = s["total_trades"] / bt_days
    print(f"{adx:<6} {s['total_trades']:<8} {tpd:<7.2f} {s['total_return']:<+10.1f} "
          f"{s['sharpe']:<8.2f} {s['win_rate']:<7.1f} {s['profit_factor']:<6.2f} {s['exit_reasons']}")
