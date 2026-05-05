"""Shared order side resolution for OKX API.

Centralises the order_side / pos_side mapping that is duplicated across
create_market_order, create_limit_order, create_stop_limit_order, and
create_stop_market_order in exchange.py.
"""


def resolve_order_side(
    side: str,
    reduce_only: bool = False,
) -> tuple[str, str]:
    """Map logical side to OKX order_side and pos_side.

    Args:
        side: "buy" or "sell" (case-insensitive). Other values default to "sell".
        reduce_only: True for close orders, False for open orders.

    Returns:
        (order_side, pos_side) tuple.
        order_side: "buy" | "sell"
        pos_side: "long" | "short"
    """
    s = side.lower()
    order_side = "buy" if s == "buy" else "sell"

    if reduce_only:
        pos_side = "long" if order_side == "sell" else "short"
    else:
        pos_side = "long" if order_side == "buy" else "short"

    return order_side, pos_side
