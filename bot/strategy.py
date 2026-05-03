from dataclasses import dataclass
from typing import Literal

import pandas as pd


@dataclass
class KeyBar:
    timestamp: pd.Timestamp
    high: float
    low: float
    close: float
    tunnel_up: float
    tunnel_dn: float


@dataclass
class EntrySignal:
    side: Literal["LONG", "SHORT"]
    key_bar: KeyBar
    stop_loss_price: float


@dataclass
class ExitSignal:
    reason: Literal["EXIT_CONDITION", "STOP_LOSS"]


def _get_st_cols(config: dict) -> tuple:
    st = config["indicators"]["supertrend"]
    p, m = st["atr_period"], st["atr_multiplier"]
    return f"SUPERT_{p}_{m}", f"SUPERTd_{p}_{m}"


def evaluate_entry_conditions(
    df: pd.DataFrame, idx: int, config: dict
) -> EntrySignal | None:
    st_val_col, st_dir_col = _get_st_cols(config)
    min_pct = config.get("risk", {}).get("min_stop_distance_pct", 0.0025)

    bar = df.iloc[idx]
    close = float(bar["close"])
    tunnel_up = float(bar["tunnel_up"])
    tunnel_dn = float(bar["tunnel_dn"])
    st_dir = int(bar[st_dir_col])  # noqa: F841

    # Previous bar for crossover detection
    prev = df.iloc[idx - 1] if idx > 0 else bar
    prev_close = float(prev["close"])
    prev_tunnel_up = float(prev["tunnel_up"])
    prev_tunnel_dn = float(prev["tunnel_dn"])

    key_bar = KeyBar(
        timestamp=df.index[idx],
        high=float(bar["high"]),
        low=float(bar["low"]),
        close=close,
        tunnel_up=tunnel_up,
        tunnel_dn=tunnel_dn,
    )

    # Volume filter on the signal bar
    vol_mult = config.get("risk", {}).get("vol_multiplier", 0.75)
    vol_avg = float(bar.get("vol_sma_20", 0))
    if vol_mult > 0 and vol_avg > 0 and float(bar["volume"]) < vol_mult * vol_avg:
        return None

    # Candle strength: close must be in top/bottom portion of the bar's range.
    # Filters weak breakouts where close drifts back to the middle.
    min_strength = config.get("risk", {}).get("candle_strength", 0.0)
    bar_range = float(bar["high"]) - float(bar["low"])
    if bar_range > 0 and min_strength > 0:
        if st_dir == 1:
            strength = (close - float(bar["low"])) / bar_range
        else:
            strength = (float(bar["high"]) - close) / bar_range
        if strength < min_strength:
            return None

    # LONG: price CROSSES ABOVE tunnel AND SUPERTd == +1 (both on same bar)
    if (prev_close <= prev_tunnel_up and close > tunnel_up) and st_dir == 1:
        sl = min(key_bar.low, key_bar.tunnel_dn)
        min_sl = close * (1.0 - min_pct)
        if sl > min_sl:
            sl = min_sl
        return EntrySignal(side="LONG", key_bar=key_bar, stop_loss_price=sl)

    # SHORT: price CROSSES BELOW tunnel AND SUPERTd == -1 (both on same bar)
    if (prev_close >= prev_tunnel_dn and close < tunnel_dn) and st_dir == -1:
        sl = max(key_bar.high, key_bar.tunnel_up)
        min_sl = close * (1.0 + min_pct)
        if sl < min_sl:
            sl = min_sl
        return EntrySignal(side="SHORT", key_bar=key_bar, stop_loss_price=sl)

    return None


def evaluate_exit_conditions(
    df: pd.DataFrame,
    idx: int,
    position_side: str,
    config: dict,
) -> ExitSignal | None:
    st_val_col, st_dir_col = _get_st_cols(config)

    bar = df.iloc[idx]
    close = float(bar["close"])
    tunnel_up = float(bar["tunnel_up"])
    tunnel_dn = float(bar["tunnel_dn"])
    st_dir = int(bar[st_dir_col])  # noqa: F841

    if position_side == "LONG":
        # Exit: close < tunnel_dn (tunnel breakout)
        if close < tunnel_dn:
            return ExitSignal(reason="EXIT_CONDITION")

    elif position_side == "SHORT":
        # Exit: close > tunnel_up (tunnel breakout)
        if close > tunnel_up:
            return ExitSignal(reason="EXIT_CONDITION")

    return None


def check_stop_loss_hit(
    df: pd.DataFrame,
    entry_idx: int,
    current_idx: int,
    position_side: str,
    stop_loss_price: float,
) -> bool:
    # Start from bar AFTER entry to avoid false trigger on entry bar itself
    start = entry_idx + 1
    if start > current_idx:
        return False
    bars_since_entry = df.iloc[start : current_idx + 1]

    if position_side == "LONG":
        return bool((bars_since_entry["low"] <= stop_loss_price).any())
    else:
        return bool((bars_since_entry["high"] >= stop_loss_price).any())


def indicator_columns_ready(df: pd.DataFrame, config: dict) -> bool:
    st_val_col, st_dir_col = _get_st_cols(config)
    required = [st_val_col, st_dir_col, "tunnel_up", "tunnel_dn", "vol_sma_20"]
    for col in required:
        if col not in df.columns:
            return False
    return True
