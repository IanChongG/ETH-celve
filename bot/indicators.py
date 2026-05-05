import numpy as np
import pandas as pd


def _ema(series: pd.Series, length: int) -> pd.Series:
    """EMA matching TradingView: SMA as seed, then recursive EMA."""
    alpha = 2.0 / (length + 1.0)
    ema = pd.Series(np.nan, index=series.index, dtype=float)

    # Seed first valid value with SMA
    if len(series) >= length:
        ema.iloc[length - 1] = float(series.iloc[:length].mean())

    # Recursive EMA
    values = series.values.astype(float)
    ema_vals = ema.values.copy()
    for i in range(length, len(values)):
        if np.isnan(ema_vals[i - 1]):
            continue
        ema_vals[i] = alpha * values[i] + (1.0 - alpha) * ema_vals[i - 1]

    return pd.Series(ema_vals, index=series.index)


def compute_dema(series: pd.Series, length: int) -> pd.Series:
    ema1 = _ema(series, length)
    ema2 = _ema(ema1, length)
    return 2.0 * ema1 - ema2


def _rma(series: pd.Series, length: int) -> pd.Series:
    """Wilder's RMA matching TradingView's atr() / rma()."""
    rma = pd.Series(np.nan, index=series.index, dtype=float)
    if len(series) >= length:
        rma.iloc[length - 1] = float(series.iloc[:length].mean())
    alpha = 1.0 / length
    vals = series.values.astype(float)
    rma_vals = rma.values.copy()
    for i in range(length, len(vals)):
        if np.isnan(rma_vals[i - 1]):
            continue
        rma_vals[i] = alpha * vals[i] + (1.0 - alpha) * rma_vals[i - 1]
    return pd.Series(rma_vals, index=series.index)


def _compute_atr(df: pd.DataFrame, period: int) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return _rma(tr, period)


def compute_supertrend(
    df: pd.DataFrame, atr_period: int, multiplier: float
) -> pd.DataFrame:
    """Supertrend matching TradingView/OKX built-in (Pine Script v4 logic).

    Pine Script reference:
      up  = hl2 - mult*atr          // basic lower band
      up1 = nz(up[1], up)           // previous final lower
      up  := close[1] > up1 ? max(up, up1) : up   // final lower
      dn  = hl2 + mult*atr          // basic upper band
      dn1 = nz(dn[1], dn)           // previous final upper
      dn  := close[1] < dn1 ? min(dn, dn1) : dn   // final upper
      trend := nz(trend[1], 1)
      trend := trend==-1 and close>dn1 ? 1 : trend==1 and close<up1 ? -1 : trend
    """
    atr = _compute_atr(df, atr_period)
    hl2 = (df["high"] + df["low"]) / 2
    close = df["close"]

    basic_upper = hl2 + multiplier * atr  # "dn" in Pine Script
    basic_lower = hl2 - multiplier * atr  # "up" in Pine Script

    final_upper = pd.Series(np.nan, index=df.index, dtype=float)
    final_lower = pd.Series(np.nan, index=df.index, dtype=float)
    st_dir = pd.Series(0, index=df.index, dtype=int)

    start = atr.first_valid_index()
    if start is None:
        result = pd.DataFrame(index=df.index)
        result[f"SUPERT_{atr_period}_{multiplier}"] = pd.Series(
            np.nan, index=df.index, dtype=float
        )
        result[f"SUPERTd_{atr_period}_{multiplier}"] = st_dir
        return result

    start_idx = df.index.get_loc(start)

    # Initialize first valid bar (Pine: nz(up[1], up) = up, nz(dn[1], dn) = dn)
    final_lower.iloc[start_idx] = basic_lower.iloc[start_idx]
    final_upper.iloc[start_idx] = basic_upper.iloc[start_idx]
    st_dir.iloc[start_idx] = 1

    for i in range(start_idx + 1, len(df)):
        if pd.isna(atr.iloc[i]):
            continue

        bl = basic_lower.iloc[i]
        bu = basic_upper.iloc[i]
        prev_fl = final_lower.iloc[i - 1]
        prev_fu = final_upper.iloc[i - 1]
        prev_close_val = close.iloc[i - 1]
        prev_dir = st_dir.iloc[i - 1]

        # Final lower band: up := close[1] > up1 ? max(up, up1) : up
        if not np.isnan(prev_fl) and prev_close_val > prev_fl:
            final_lower.iloc[i] = max(bl, prev_fl)
        else:
            final_lower.iloc[i] = bl

        # Final upper band: dn := close[1] < dn1 ? min(dn, dn1) : dn
        if not np.isnan(prev_fu) and prev_close_val < prev_fu:
            final_upper.iloc[i] = min(bu, prev_fu)
        else:
            final_upper.iloc[i] = bu

        # Direction flip (uses PREVIOUS bar final bands = dn1/up1 in Pine)
        if prev_dir == -1 and close.iloc[i] > prev_fu:
            st_dir.iloc[i] = 1
        elif prev_dir == 1 and close.iloc[i] < prev_fl:
            st_dir.iloc[i] = -1
        else:
            st_dir.iloc[i] = prev_dir

    # Supertrend line: bullish=final_lower (up), bearish=final_upper (dn)
    st_value = pd.Series(np.nan, index=df.index, dtype=float)
    for i in range(start_idx, len(df)):
        if st_dir.iloc[i] == 1:
            st_value.iloc[i] = final_lower.iloc[i]
        elif st_dir.iloc[i] == -1:
            st_value.iloc[i] = final_upper.iloc[i]

    result = pd.DataFrame(index=df.index)
    result[f"SUPERT_{atr_period}_{multiplier}"] = st_value
    result[f"SUPERTd_{atr_period}_{multiplier}"] = st_dir
    return result


def compute_adaptive_supertrend(
    df: pd.DataFrame, atr_period: int = 8, base_mult: float = 4.0
) -> pd.DataFrame:
    """Adaptive Supertrend: multiplier adjusts with volatility.

    multiplier = base_mult + (ATR(20) / close * 100)
    Clamped to [2.5, 5.5] range.
    """
    atr_20 = _compute_atr(df, 20)
    close = df["close"].astype(float)

    # Adaptive multiplier: higher in volatile markets, lower in calm
    raw_mult = base_mult + (atr_20 / close * 100)
    adaptive_mult = raw_mult.clip(lower=2.5, upper=5.5)

    # Compute Supertrend with adaptive multiplier per bar
    atr = _compute_atr(df, atr_period)
    hl2 = (df["high"] + df["low"]) / 2

    basic_upper = hl2 + adaptive_mult * atr
    basic_lower = hl2 - adaptive_mult * atr

    final_upper = pd.Series(np.nan, index=df.index, dtype=float)
    final_lower = pd.Series(np.nan, index=df.index, dtype=float)
    st_dir = pd.Series(0, index=df.index, dtype=int)

    start = atr.first_valid_index()
    if start is None:
        result = pd.DataFrame(index=df.index)
        result[f"SUPERT_{atr_period}_{base_mult}"] = pd.Series(np.nan, index=df.index, dtype=float)
        result[f"SUPERTd_{atr_period}_{base_mult}"] = st_dir
        return result

    start_idx = df.index.get_loc(start)
    final_lower.iloc[start_idx] = basic_lower.iloc[start_idx]
    final_upper.iloc[start_idx] = basic_upper.iloc[start_idx]
    st_dir.iloc[start_idx] = 1

    for i in range(start_idx + 1, len(df)):
        if pd.isna(atr.iloc[i]):
            continue

        bl = basic_lower.iloc[i]
        bu = basic_upper.iloc[i]
        prev_fl = final_lower.iloc[i - 1]
        prev_fu = final_upper.iloc[i - 1]
        prev_close_val = close.iloc[i - 1]
        prev_dir = st_dir.iloc[i - 1]

        if not np.isnan(prev_fl) and prev_close_val > prev_fl:
            final_lower.iloc[i] = max(bl, prev_fl)
        else:
            final_lower.iloc[i] = bl

        if not np.isnan(prev_fu) and prev_close_val < prev_fu:
            final_upper.iloc[i] = min(bu, prev_fu)
        else:
            final_upper.iloc[i] = bu

        if prev_dir == -1 and close.iloc[i] > prev_fu:
            st_dir.iloc[i] = 1
        elif prev_dir == 1 and close.iloc[i] < prev_fl:
            st_dir.iloc[i] = -1
        else:
            st_dir.iloc[i] = prev_dir

    st_value = pd.Series(np.nan, index=df.index, dtype=float)
    for i in range(start_idx, len(df)):
        if st_dir.iloc[i] == 1:
            st_value.iloc[i] = final_lower.iloc[i]
        elif st_dir.iloc[i] == -1:
            st_value.iloc[i] = final_upper.iloc[i]

    result = pd.DataFrame(index=df.index)
    result[f"SUPERT_{atr_period}_{base_mult}"] = st_value
    result[f"SUPERTd_{atr_period}_{base_mult}"] = st_dir
    return result


def compute_tunnel(df: pd.DataFrame, short_len: int, long_len: int) -> pd.DataFrame:
    dema_short = compute_dema(df["close"], short_len)
    dema_long = compute_dema(df["close"], long_len)

    result = pd.DataFrame(index=df.index)
    result["dema_short"] = dema_short
    result["dema_long"] = dema_long
    result["tunnel_up"] = np.maximum(dema_short, dema_long)
    result["tunnel_dn"] = np.minimum(dema_short, dema_long)
    return result


def compute_adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ADX (Average Directional Index) measuring trend strength (0-100).

    Uses Wilder's smoothing (RMA) matching TradingView's ta.dmi().
    ADX > 25 indicates strong trend; ADX < 20 indicates choppy/range-bound.
    """
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    close = df["close"].astype(float)
    prev_high = high.shift(1)
    prev_low = low.shift(1)
    prev_close = close.shift(1)

    # True Range
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)

    # Directional Movement
    plus_dm = high - prev_high
    minus_dm = prev_low - low

    # +DM: only positive, and must be > -DM on same bar
    plus_dm = plus_dm.where((plus_dm > 0) & (plus_dm > minus_dm), 0.0)
    minus_dm = minus_dm.where((minus_dm > 0) & (minus_dm > plus_dm), 0.0)

    # Smooth with RMA (Wilder's)
    atr_smooth = _rma(tr, period)
    plus_di_raw = _rma(plus_dm, period)
    minus_di_raw = _rma(minus_dm, period)

    # +DI and -DI (avoid division by zero)
    plus_di = pd.Series(np.where(atr_smooth > 0, plus_di_raw / atr_smooth * 100, 0),
                        index=df.index)
    minus_di = pd.Series(np.where(atr_smooth > 0, minus_di_raw / atr_smooth * 100, 0),
                         index=df.index)

    # DX and ADX
    di_sum = plus_di + minus_di
    dx = pd.Series(np.where(di_sum > 0, (plus_di - minus_di).abs() / di_sum * 100, 0),
                   index=df.index)
    adx = _rma(dx, period)

    return adx


def compute_all_indicators(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    st_cfg = config["indicators"]["supertrend"]

    # Use adaptive Supertrend if configured
    use_adaptive = config.get("risk", {}).get("adaptive_supertrend", False)
    if use_adaptive:
        st = compute_adaptive_supertrend(df, st_cfg["atr_period"], st_cfg["atr_multiplier"])
    else:
        st = compute_supertrend(df, st_cfg["atr_period"], st_cfg["atr_multiplier"])

    ds_cfg = config["indicators"]["dema_short"]
    dl_cfg = config["indicators"]["dema_long"]
    tunnel = compute_tunnel(df, ds_cfg["length"], dl_cfg["length"])

    vol_sma = df["volume"].rolling(20).mean()
    vol_sma.name = "vol_sma_20"

    adx = compute_adx(df, period=14)

    df = df.join(st).join(tunnel)
    df["vol_sma_20"] = vol_sma
    df["adx_14"] = adx
    return df
