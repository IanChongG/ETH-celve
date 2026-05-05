from dataclasses import dataclass
from typing import Literal

import numpy as np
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
    reason: Literal["EXIT_CONDITION", "STOP_LOSS", "ST_FLIP", "TUNNEL_TOUCH"]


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

    # ADX trend strength filter: skip entries in choppy markets
    adx_threshold = config.get("risk", {}).get("adx_threshold", 0)
    if adx_threshold > 0:
        adx_col = "adx_14"
        if adx_col in df.columns:
            adx_val = float(bar.get(adx_col, 0))
            if not np.isnan(adx_val) and adx_val < adx_threshold:
                return None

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

    # Enhanced volume confirmation: volume spike required
    vol_spike_mult = config.get("risk", {}).get("vol_spike_mult", 0)
    if vol_spike_mult > 0 and idx > 0:
        prev_vol = float(df.iloc[idx - 1]["volume"])
        curr_vol = float(bar["volume"])
        if prev_vol > 0 and curr_vol < prev_vol * vol_spike_mult:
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
    """Exit on Supertrend direction flip (primary) or tunnel crossing (fallback).

    ST flip exit lets winners run longer — only exits when trend truly reverses,
    not on every minor tunnel pullback.
    """
    st_val_col, st_dir_col = _get_st_cols(config)

    bar = df.iloc[idx]
    close = float(bar["close"])
    tunnel_up = float(bar["tunnel_up"])
    tunnel_dn = float(bar["tunnel_dn"])
    st_dir = int(bar[st_dir_col])

    exit_mode = config.get("risk", {}).get("exit_mode", "st_flip")

    if exit_mode == "st_flip":
        # Exit when Supertrend direction flips against position
        if position_side == "LONG" and st_dir == -1:
            return ExitSignal(reason="ST_FLIP")
        elif position_side == "SHORT" and st_dir == 1:
            return ExitSignal(reason="ST_FLIP")
    elif exit_mode == "tunnel_touch":
        # Take profit when price touches the tunnel boundary
        # LONG entered above tunnel_up, exit when close comes back to tunnel_up
        if position_side == "LONG" and close <= tunnel_up:
            return ExitSignal(reason="TUNNEL_TOUCH")
        # SHORT entered below tunnel_dn, exit when close comes back to tunnel_dn
        elif position_side == "SHORT" and close >= tunnel_dn:
            return ExitSignal(reason="TUNNEL_TOUCH")
    else:
        # Legacy tunnel exit (price crosses through entire tunnel)
        if position_side == "LONG" and close < tunnel_dn:
            return ExitSignal(reason="EXIT_CONDITION")
        elif position_side == "SHORT" and close > tunnel_up:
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


def check_max_hold(
    entry_idx: int,
    current_idx: int,
    max_hold_bars: int,
) -> bool:
    """Check if position has been held longer than max_hold_bars."""
    if max_hold_bars <= 0:
        return False
    return (current_idx - entry_idx) >= max_hold_bars


def indicator_columns_ready(df: pd.DataFrame, config: dict) -> bool:
    st_val_col, st_dir_col = _get_st_cols(config)
    required = [st_val_col, st_dir_col, "tunnel_up", "tunnel_dn", "vol_sma_20"]
    for col in required:
        if col not in df.columns:
            return False
    return True
