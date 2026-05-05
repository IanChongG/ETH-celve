"""Shared position sizing logic for live trading and backtesting.

Centralises the margin / leverage / contract count calculation so that
executor.py and backtest.py stay consistent.
"""


def calculate_position_size(
    capital: float,
    price: float,
    capital_pct: float = 5.0,
    leverage: int = 100,
    ct_val: float = 0.1,
) -> float:
    """Return ETH amount for a trade given capital and price.

    Args:
        capital: Available USDT balance (or initial capital for backtest).
        price: Entry price of the instrument.
        capital_pct: Percentage of capital to use as margin.
        leverage: Leverage multiplier.
        ct_val: Contract value in ETH (OKX standard = 0.1).

    Returns:
        Position size in ETH (rounded to whole contracts).
        Returns 0.0 when parameters are invalid.
    """
    if capital <= 0 or price <= 0:
        return 0.0

    margin = capital * capital_pct / 100.0
    position_value = margin * leverage
    eth_amount = position_value / price
    contracts = max(1, round(eth_amount / ct_val))
    return contracts * ct_val
