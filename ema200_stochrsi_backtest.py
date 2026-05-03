"""
Stoch RSI + EMA200 + 关键K线 策略回测
ETH-USDT-SWAP | 5m | 5%保证金 x 100x杠杆 | 1.5盈亏比
"""
import pandas as pd
import numpy as np

# ── 参数配置 ───────────────────────────────────────────────────────
SYMBOL = "ETH-USDT-SWAP"
CACHE_FILE = "data/eth_5m_1year.csv"
INITIAL_CAPITAL = 5000.0
CAPITAL_PCT = 5        # 保证金比例 %
LEVERAGE = 100          # 杠杆倍数
RR_RATIO = 1.5          # 固定盈亏比
SWING_LOOKBACK = 5      # 阶段极值回溯K线数
MARGIN_MMR = 0.005      # 维持保证金率

# 关键K线阈值
MAX_SHADOW_RATIO = 0.1   # 影线占比上限
MIN_BODY_RATIO = 1.5     # 实体 vs 均值的倍数下限

# Stoch RSI 参数
RSI_PERIOD = 14
STOCH_PERIOD = 14
K_SMOOTH = 3
D_SMOOTH = 3

# ── 指标计算 ───────────────────────────────────────────────────────

def _ema(series: pd.Series, length: int) -> pd.Series:
    """EMA: alpha=2/(length+1), SMA种子 (TradingView ta.ema 行为)"""
    alpha = 2.0 / (length + 1.0)
    ema = pd.Series(np.nan, index=series.index, dtype=float)
    if len(series) >= length:
        ema.iloc[length - 1] = float(series.iloc[:length].mean())
    vals = series.values.astype(float)
    ema_vals = ema.values.copy()
    for i in range(length, len(vals)):
        if np.isnan(ema_vals[i - 1]):
            continue
        ema_vals[i] = alpha * vals[i] + (1.0 - alpha) * ema_vals[i - 1]
    return pd.Series(ema_vals, index=series.index)


def _rma(series: pd.Series, period: int) -> pd.Series:
    """Wilder's RMA: alpha=1/period, SMA种子 (TradingView ta.rma 行为)"""
    alpha = 1.0 / period
    rma = pd.Series(np.nan, index=series.index, dtype=float)
    if len(series) >= period:
        rma.iloc[period - 1] = float(series.iloc[:period].mean())
    vals = series.values.astype(float)
    rma_vals = rma.values.copy()
    for i in range(period, len(vals)):
        if np.isnan(rma_vals[i - 1]):
            continue
        rma_vals[i] = alpha * vals[i] + (1.0 - alpha) * rma_vals[i - 1]
    return pd.Series(rma_vals, index=series.index)


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI (TradingView ta.rsi 行为)"""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = _rma(gain, period)
    avg_loss = _rma(loss, period)
    rs = avg_gain / avg_loss
    rsi = 100.0 - 100.0 / (1.0 + rs)
    rsi[avg_loss == 0] = 100.0
    return rsi


def compute_stoch_rsi(df: pd.DataFrame) -> pd.DataFrame:
    """
    Stochastic RSI (TradingView 行为):
      rsi = ta.rsi(close, 14)
      k_raw = ta.stoch(rsi, rsi, rsi, 14) = (rsi - min14) / (max14 - min14) * 100
      k = ta.sma(k_raw, 3)
      d = ta.sma(k, 3)
    """
    rsi = compute_rsi(df["close"], RSI_PERIOD)
    min_rsi = rsi.rolling(window=STOCH_PERIOD).min()
    max_rsi = rsi.rolling(window=STOCH_PERIOD).max()
    denom = max_rsi - min_rsi
    k_raw = pd.Series(0.0, index=df.index)
    mask = denom > 0
    k_raw[mask] = (rsi[mask] - min_rsi[mask]) / denom[mask] * 100.0
    k_raw[~mask] = 0.0
    k = k_raw.rolling(window=K_SMOOTH).mean()
    d = k.rolling(window=D_SMOOTH).mean()
    result = pd.DataFrame(index=df.index)
    result["stoch_k"] = k
    result["stoch_d"] = d
    return result


def compute_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """添加所有策略需要的指标列"""
    df["ema_200"] = _ema(df["close"], 200)

    sr = compute_stoch_rsi(df)
    df["stoch_k"] = sr["stoch_k"]
    df["stoch_d"] = sr["stoch_d"]

    # K线解剖
    df["body"] = (df["close"] - df["open"]).abs()
    df["total_range"] = df["high"] - df["low"]
    df["avg_body_20"] = df["body"].rolling(20).mean()
    df["is_green"] = df["close"] > df["open"]
    df["is_red"] = df["close"] < df["open"]

    open_val = df["open"]
    close_val = df["close"]
    df["upper_shadow"] = df["high"] - np.maximum(open_val, close_val)
    df["lower_shadow"] = np.minimum(open_val, close_val) - df["low"]

    return df


# ── 策略逻辑 ───────────────────────────────────────────────────────

def _find_prev_green_candle(df: pd.DataFrame, idx: int) -> tuple | None:
    """向前查找最近一根阳线，返回 (index, high) 或 None"""
    for i in range(idx - 1, max(idx - 101, -1), -1):
        if df.iloc[i]["is_green"]:
            return i, float(df.iloc[i]["high"])
    return None


def _find_prev_red_candle(df: pd.DataFrame, idx: int) -> tuple | None:
    """向前查找最近一根阴线，返回 (index, low) 或 None"""
    for i in range(idx - 1, max(idx - 101, -1), -1):
        if df.iloc[i]["is_red"]:
            return i, float(df.iloc[i]["low"])
    return None


def _is_key_green_candle(df: pd.DataFrame, idx: int) -> bool:
    """检查是否为做多关键阳线"""
    bar = df.iloc[idx]
    if not bar["is_green"]:
        return False
    total_range = float(bar["total_range"])
    if total_range <= 0:
        return False
    lower_shadow = float(bar["lower_shadow"])
    if lower_shadow / total_range > MAX_SHADOW_RATIO:
        return False
    body = float(bar["body"])
    avg_body = float(bar["avg_body_20"])
    if pd.isna(avg_body) or avg_body <= 0:
        return False
    if body < avg_body * MIN_BODY_RATIO:
        return False
    prev = _find_prev_green_candle(df, idx)
    if prev is None:
        return False
    if float(bar["high"]) <= prev[1]:
        return False
    return True


def _is_key_red_candle(df: pd.DataFrame, idx: int) -> bool:
    """检查是否为做空关键阴线"""
    bar = df.iloc[idx]
    if not bar["is_red"]:
        return False
    total_range = float(bar["total_range"])
    if total_range <= 0:
        return False
    upper_shadow = float(bar["upper_shadow"])
    if upper_shadow / total_range > MAX_SHADOW_RATIO:
        return False
    body = float(bar["body"])
    avg_body = float(bar["avg_body_20"])
    if pd.isna(avg_body) or avg_body <= 0:
        return False
    if body < avg_body * MIN_BODY_RATIO:
        return False
    prev = _find_prev_red_candle(df, idx)
    if prev is None:
        return False
    if float(bar["low"]) >= prev[1]:
        return False
    return True


def _detect_stoch_golden_cross(df: pd.DataFrame, idx: int) -> bool:
    """
    Stoch RSI 超卖区金叉:
    prev_k <= prev_d AND curr_k > curr_d AND k < 20 AND d < 20
    """
    if idx < 1:
        return False
    prev_k = float(df.iloc[idx - 1]["stoch_k"])
    prev_d = float(df.iloc[idx - 1]["stoch_d"])
    curr_k = float(df.iloc[idx]["stoch_k"])
    curr_d = float(df.iloc[idx]["stoch_d"])
    if any(pd.isna(v) for v in [prev_k, prev_d, curr_k, curr_d]):
        return False
    return (prev_k <= prev_d and curr_k > curr_d
            and curr_k < 20 and curr_d < 20)


def _detect_stoch_death_cross(df: pd.DataFrame, idx: int) -> bool:
    """
    Stoch RSI 超买区死叉:
    prev_k >= prev_d AND curr_k < curr_d AND k > 80 AND d > 80
    """
    if idx < 1:
        return False
    prev_k = float(df.iloc[idx - 1]["stoch_k"])
    prev_d = float(df.iloc[idx - 1]["stoch_d"])
    curr_k = float(df.iloc[idx]["stoch_k"])
    curr_d = float(df.iloc[idx]["stoch_d"])
    if any(pd.isna(v) for v in [prev_k, prev_d, curr_k, curr_d]):
        return False
    return (prev_k >= prev_d and curr_k < curr_d
            and curr_k > 80 and curr_d > 80)


def _swing_low(df: pd.DataFrame, idx: int, lookback: int) -> float:
    """近 lookback 根K线最低价（含当前）"""
    start = max(0, idx - lookback + 1)
    return float(df.iloc[start:idx + 1]["low"].min())


def _swing_high(df: pd.DataFrame, idx: int, lookback: int) -> float:
    """近 lookback 根K线最高价（含当前）"""
    start = max(0, idx - lookback + 1)
    return float(df.iloc[start:idx + 1]["high"].max())


def evaluate_entry(df: pd.DataFrame, idx: int) -> dict | None:
    """
    检查入场信号。返回 dict 或 None。
    """
    bar = df.iloc[idx]
    close = float(bar["close"])
    ema_200 = float(bar["ema_200"])

    if pd.isna(ema_200):
        return None

    # ── 做多 ──
    if close > ema_200:
        if not _detect_stoch_golden_cross(df, idx):
            return None
        if not _is_key_green_candle(df, idx):
            return None

        key_low = float(bar["low"])
        sw_low = _swing_low(df, idx, SWING_LOOKBACK)
        sl = min(key_low, sw_low)
        tp = close + RR_RATIO * (close - sl)

        return {
            "side": "LONG",
            "entry_price": close,
            "sl": sl,
            "tp": tp,
            "key_high": float(bar["high"]),
            "key_low": key_low,
        }

    # ── 做空 ──
    if close < ema_200:
        if not _detect_stoch_death_cross(df, idx):
            return None
        if not _is_key_red_candle(df, idx):
            return None

        key_high = float(bar["high"])
        sw_high = _swing_high(df, idx, SWING_LOOKBACK)
        sl = max(key_high, sw_high)
        tp = close - RR_RATIO * (sl - close)

        return {
            "side": "SHORT",
            "entry_price": close,
            "sl": sl,
            "tp": tp,
            "key_high": key_high,
            "key_low": float(bar["low"]),
        }

    return None


def _check_price_hit(df: pd.DataFrame, entry_idx: int, current_idx: int,
                     side: str, level: float, use_high: bool) -> bool:
    """通用价格触及检测：入场后K线中是否触及指定价位"""
    start = entry_idx + 1
    if start > current_idx:
        return False
    bars = df.iloc[start: current_idx + 1]
    col = "high" if use_high else "low"
    if side == "LONG":
        return bool((bars[col] >= level).any()) if use_high else bool((bars[col] <= level).any())
    else:
        return bool((bars[col] <= level).any()) if not use_high else bool((bars[col] >= level).any())


# ── 回测引擎 ───────────────────────────────────────────────────────

def run_backtest(df: pd.DataFrame) -> dict:
    print("Computing indicators...")
    df = compute_all_indicators(df)
    print(f"Running backtest ({CAPITAL_PCT}% margin x {LEVERAGE}x, "
          f"RR={RR_RATIO}, {SYMBOL} 5m)\n")

    position = None
    trades = []
    capital = INITIAL_CAPITAL
    initial_capital = capital
    total_liquidations = 0
    warmup = 200

    equity_curve = [(df.index[warmup], capital)]

    for i in range(warmup, len(df)):
        bar = df.iloc[i]
        t = df.index[i]

        # 检查必要列是否有值
        required = ["close", "ema_200", "stoch_k", "stoch_d"]
        if any(pd.isna(bar.get(c)) for c in required):
            continue

        if position is None:
            sig = evaluate_entry(df, i)
            if sig:
                entry_price = sig["entry_price"]
                margin = capital * CAPITAL_PCT / 100.0
                pos_value = margin * LEVERAGE
                pos_size = pos_value / entry_price

                # 全仓爆仓价
                mmr = MARGIN_MMR
                if sig["side"] == "LONG":
                    liq_price = (pos_value - capital) / (pos_size * (1.0 - mmr))
                else:
                    liq_price = (pos_value + capital) / (pos_size * (1.0 + mmr))

                position = {
                    "side": sig["side"],
                    "entry_idx": i,
                    "entry_price": entry_price,
                    "sl": sig["sl"],
                    "tp": sig["tp"],
                    "liq_price": liq_price,
                    "pos_size": pos_size,
                    "entry_time": str(t),
                }
        else:
            side = position["side"]
            entry_i = position["entry_idx"]
            sl = position["sl"]
            tp = position["tp"]
            liq = position["liq_price"]
            pos_size = position["pos_size"]
            exit_price = None
            exit_reason = None

            # 1. 爆仓检查
            if side == "LONG":
                liq_hit = float(bar["low"]) <= liq
            else:
                liq_hit = float(bar["high"]) >= liq

            if liq_hit:
                exit_price = liq
                exit_reason = "LIQUIDATION"
                total_liquidations += 1
            # 2. 止损
            elif _check_price_hit(df, entry_i, i, side, sl,
                                  use_high=(side == "SHORT")):
                exit_price = sl
                exit_reason = "STOP_LOSS"
            # 3. 止盈
            elif _check_price_hit(df, entry_i, i, side, tp,
                                  use_high=(side == "LONG")):
                exit_price = tp
                exit_reason = "TAKE_PROFIT"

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
                    "tp": tp,
                    "pos_size": round(pos_size, 4),
                    "reason": exit_reason,
                    "pnl_usd": round(pnl, 2),
                })
                position = None

        # 每8小时记录一次权益
        if i % 96 == 0:
            equity_curve.append((t, capital))

    # 结束强制平仓
    if position:
        last = float(df.iloc[-1]["close"])
        side = position["side"]
        pos_size = position["pos_size"]
        if side == "LONG":
            pnl = (last - position["entry_price"]) * pos_size
        else:
            pnl = (position["entry_price"] - last) * pos_size
        capital += pnl
        trades.append({
            "entry_time": position["entry_time"],
            "exit_time": str(df.index[-1]),
            "side": side,
            "entry_price": position["entry_price"],
            "exit_price": last,
            "sl": position["sl"],
            "tp": position["tp"],
            "pos_size": round(pos_size, 4),
            "reason": "END_OF_DATA",
            "pnl_usd": round(pnl, 2),
        })

    equity_curve.append((df.index[-1], capital))

    # ── 统计 ──
    tdf = pd.DataFrame(trades)
    if len(tdf) == 0:
        return {"total_trades": 0}

    wins = tdf[tdf["pnl_usd"] > 0]
    losses = tdf[tdf["pnl_usd"] <= 0]

    eq_times = [e[0] for e in equity_curve]
    eq_vals = [e[1] for e in equity_curve]
    eq_s = pd.Series(eq_vals, index=eq_times)
    peak = eq_s.cummax()
    max_dd = ((eq_s - peak) / peak * 100).min()

    rets = tdf["pnl_usd"].values
    sharpe = (np.mean(rets) / np.std(rets)) * np.sqrt(len(tdf)) if np.std(rets) > 0 else 0.0

    tw = wins["pnl_usd"].sum()
    tl = abs(losses["pnl_usd"].sum())
    pf = tw / tl if tl > 0 else float("inf")

    tdf["exit_dt"] = pd.to_datetime(tdf["exit_time"])
    tdf["month"] = tdf["exit_dt"].dt.to_period("M")
    monthly = tdf.groupby("month")["pnl_usd"].sum()

    return {
        "total_trades": len(tdf),
        "winning": len(wins),
        "losing": len(losses),
        "win_rate": round(len(wins) / len(tdf) * 100, 1),
        "total_pnl": round(tdf["pnl_usd"].sum(), 2),
        "total_return": round((capital - initial_capital) / initial_capital * 100, 2),
        "initial": initial_capital,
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
        "trades": tdf,
    }


# ── 主程序 ─────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  Stoch RSI + EMA200 + 关键K线 — 1-Year Backtest")
    print(f"  {SYMBOL} | 5m | {CAPITAL_PCT}% margin x {LEVERAGE}x | "
          f"RR={RR_RATIO} | ${INITIAL_CAPITAL:,} initial")
    print("=" * 60 + "\n")

    print(f"Loading data from {CACHE_FILE}...")
    df = pd.read_csv(CACHE_FILE, index_col=0, parse_dates=True)
    print(f"  {len(df)} candles, {df.index[0]} to {df.index[-1]}\n")

    stats = run_backtest(df)

    if stats.get("total_trades", 0) == 0:
        print("No trades generated. Check strategy parameters.")
        return

    print("\n" + "=" * 60)
    print("  BACKTEST RESULTS")
    print("=" * 60)
    print(f"  Period:           {df.index[0]} to {df.index[-1]}")
    print(f"  Candles:          {len(df)}")
    print(f"  ──────────────────────────────────────────")
    print(f"  Total Trades:     {stats['total_trades']}")
    print(f"  Long / Short:     {stats['longs']} / {stats['shorts']}")
    print(f"  Win Rate:         {stats['win_rate']}%")
    print(f"  Winning/Losing:   {stats['winning']} / {stats['losing']}")
    print(f"  ──────────────────────────────────────────")
    print(f"  Initial Capital:  ${stats['initial']:,.2f}")
    print(f"  Final Capital:    ${stats['final']:,.2f}")
    print(f"  Total PnL:        ${stats['total_pnl']:+,.2f}")
    print(f"  Total Return:     {stats['total_return']:+.1f}%")
    print(f"  ──────────────────────────────────────────")
    print(f"  Avg Win:          ${stats['avg_win']:+,.2f}")
    print(f"  Avg Loss:         ${stats['avg_loss']:+,.2f}")
    print(f"  Max Win:          ${stats['max_win']:+,.2f}")
    print(f"  Max Loss:         ${stats['max_loss']:+,.2f}")
    print(f"  Profit Factor:    {stats['profit_factor']}")
    print(f"  Max Drawdown:     {stats['max_drawdown']}%")
    print(f"  Sharpe Ratio:     {stats['sharpe']}")
    print(f"  ──────────────────────────────────────────")
    print(f"  Liquidations:     {stats.get('liquidations', 0)}")
    print(f"  Exit Reasons:     {stats['exit_reasons']}")
    print(f"  ──────────────────────────────────────────")
    print(f"  Monthly PnL:")
    for m, v in stats["monthly"].items():
        print(f"    {m}: ${v:+,.2f}")
    print("=" * 60)

    # 输出近10笔交易明细
    print("\n  Last 10 Trades:")
    print(stats["trades"][["entry_time", "exit_time", "side", "entry_price",
                           "exit_price", "reason", "pnl_usd"]].tail(10).to_string(index=False))


if __name__ == "__main__":
    main()
