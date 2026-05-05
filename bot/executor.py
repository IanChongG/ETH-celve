import time
from typing import Literal

from loguru import logger

from bot.exchange import ExchangeClient
from bot.state import BotState, KeyBarData
from bot.strategy import EntrySignal


LIMIT_TIMEOUT_SEC = 5
LIMIT_PRICE_OFFSET = 0.0002
STOP_LIMIT_SLIPPAGE = 0.001
COOLDOWN_BARS = 3


class OrderExecutor:
    def __init__(self, exchange: ExchangeClient, state: BotState, config: dict):
        self.exchange = exchange
        self.state = state
        self.config = config
        self.dry_run = False
        self.last_exit_idx: int | None = state.last_exit_idx

    def is_in_cooldown(self, current_idx: int) -> bool:
        """Check if we're within cooldown period after last exit."""
        if self.last_exit_idx is None:
            return False
        return (current_idx - self.last_exit_idx) < COOLDOWN_BARS

    def _calculate_position_size(self, price: float) -> float:
        """Calculate position size using configured capital_pct. Returns ETH amount."""
        if self.dry_run:
            return self.config["risk"].get("order_size_eth", 0.1)
        balance = self.exchange.get_balance("USDT")
        min_balance = 10.0  # minimum USDT to trade
        if balance < min_balance:
            logger.warning(
                "Balance {:.2f} USDT below minimum {:.2f} — cannot trade",
                balance,
                min_balance,
            )
            return 0.0
        from bot.position_sizing import calculate_position_size

        capital_pct = self.config.get("risk", {}).get("capital_pct", 5.0)
        return calculate_position_size(balance, price, capital_pct)

    def _get_current_price(self) -> float:
        """Fetch last traded price for limit order reference."""
        try:
            return self.exchange.fetch_ticker_price()
        except Exception as e:
            logger.warning("Could not fetch ticker: {} — using default 0", e)
            return 0.0

    def _limit_with_fallback(
        self,
        side: Literal["buy", "sell"],
        amount: float,
        price: float,
        reduce_only: bool = False,
    ) -> dict | None:
        """Place limit order at given price, wait for fill, fallback to market.

        If price is 0, fetches current ticker price first.
        """
        if price <= 0:
            price = self._get_current_price()
            if price <= 0:
                logger.warning("No valid price for limit, using market directly")
                return self.exchange.create_market_order(side, amount, reduce_only)

        try:
            order = self.exchange.create_limit_order(side, amount, price, reduce_only)
            data = order.get("data", [])
            order_id = data[0].get("ordId", "") if data else ""
            if not order_id:
                logger.warning("Limit order returned no ID, using market")
                return self.exchange.create_market_order(side, amount, reduce_only)
        except Exception as e:
            logger.warning("Limit order failed ({}), falling back to market", e)
            return self.exchange.create_market_order(side, amount, reduce_only)

        logger.info("Limit order placed at {:.2f} | {}", price, order_id)

        filled = False
        status_failures = 0
        for _ in range(LIMIT_TIMEOUT_SEC * 2):
            time.sleep(0.5)
            try:
                if self.exchange.fetch_order_status(order_id) == "closed":
                    filled = True
                    logger.info("Limit order filled | {}", order_id)
                    break
            except Exception as e:
                status_failures += 1
                logger.warning(
                    "Order status check failed ({}/{}): {} | {}",
                    status_failures,
                    LIMIT_TIMEOUT_SEC * 2,
                    e,
                    order_id,
                )
                if status_failures >= 3:
                    logger.error(
                        "Too many status check failures ({}), skipping to market",
                        status_failures,
                    )
                    break

        if filled:
            return {"id": order_id}

        adj_price = round(
            price * (1 - LIMIT_PRICE_OFFSET)
            if side == "sell"
            else price * (1 + LIMIT_PRICE_OFFSET),
            2,
        )
        logger.info(
            "Limit not filled in {}s, amending {} -> {:.2f}",
            LIMIT_TIMEOUT_SEC,
            order_id,
            adj_price,
        )
        try:
            self.exchange.amend_order(order_id, adj_price)
        except Exception as e:
            logger.error("Amend order failed for {}: {}", order_id, e)

        for _ in range(4):
            time.sleep(0.5)
            try:
                if self.exchange.fetch_order_status(order_id) == "closed":
                    filled = True
                    logger.info("Limit filled after amend | {}", order_id)
                    break
            except Exception as e:
                logger.warning("Amend status check failed: {} | {}", e, order_id)

        if filled:
            return {"id": order_id}

        logger.warning("Limit unfilled, cancelling and using market")
        try:
            self.exchange.cancel_order(order_id)
        except Exception as e:
            logger.error("Cancel failed: {}", e)
        return self.exchange.create_market_order(side, amount, reduce_only)

    def enter_position(self, signal: EntrySignal, entry_idx: int = 0) -> None:
        side = signal.side
        kb = signal.key_bar
        amount = self._calculate_position_size(kb.close)
        if amount <= 0:
            logger.error("Cannot enter: position size is 0")
            return

        kb_data = KeyBarData(
            timestamp=str(kb.timestamp),
            high=kb.high,
            low=kb.low,
            close=kb.close,
            tunnel_up=kb.tunnel_up,
            tunnel_dn=kb.tunnel_dn,
        )

        logger.info(
            ">>> ENTRY SIGNAL: {} | Price={:.2f} | Size={:.2f}ETH | SL={:.2f} | idx={}",
            side,
            kb.close,
            amount,
            signal.stop_loss_price,
            entry_idx,
        )

        if self.dry_run:
            logger.info(
                "[DRY-RUN] Would {} {} ETH at {:.2f} (limit-first)",
                side,
                amount,
                kb.close,
            )
            logger.info(
                "[DRY-RUN] Would place stop-limit at {:.2f}", signal.stop_loss_price
            )
            # Still record state so the UI shows the simulated position
            self.state.record_entry(
                side, kb_data, signal.stop_loss_price, entry_idx, amount
            )
            return

        order_side = "buy" if side == "LONG" else "sell"
        order = self._limit_with_fallback(order_side, amount, kb.close)
        if order is None:
            logger.error("Entry order failed completely")
            return

        # Place stop-loss FIRST, then record state — prevents unprotected positions
        sl_side = "sell" if side == "LONG" else "buy"
        sl_stop = round(signal.stop_loss_price, 2)
        sl_limit = round(
            sl_stop * (1 - STOP_LIMIT_SLIPPAGE)
            if side == "LONG"
            else sl_stop * (1 + STOP_LIMIT_SLIPPAGE),
            2,
        )
        sl_placed = False
        try:
            sl_order = self.exchange.create_stop_limit_order(
                sl_side, amount, sl_stop, sl_limit
            )
            algo_id = sl_order.get("data", [{}])[0].get("algoId", "?")
            logger.info(
                "Stop-limit: trigger={:.2f} limit={:.2f} | {}",
                sl_stop,
                sl_limit,
                algo_id,
            )
            sl_placed = True
        except Exception as e:
            logger.error("Stop-limit failed: {} — fallback to stop-market", e)
            try:
                self.exchange.create_stop_market_order(sl_side, amount, sl_stop)
                logger.warning("Stop-market fallback at {:.2f}", sl_stop)
                sl_placed = True
            except Exception as e2:
                logger.error("Stop-market also failed: {}", e2)

        if not sl_placed:
            logger.error("SL FAILED — closing position immediately to prevent unlimited loss")
            try:
                self.exchange.cancel_all_orders()
                close_side = "sell" if side == "LONG" else "buy"
                self._limit_with_fallback(close_side, amount, 0, reduce_only=True)
                logger.warning("Emergency close submitted for {} {} ETH", side, amount)
            except Exception as close_err:
                logger.critical("EMERGENCY CLOSE ALSO FAILED: {} — MANUAL INTERVENTION REQUIRED", close_err)
            return  # do NOT record state — position should not exist

        # SL is safely placed — now record state
        self.state.record_entry(
            side, kb_data, signal.stop_loss_price, entry_idx, amount
        )

    def exit_position(self, reason: str, exit_idx: int = 0) -> None:
        logger.info(
            "<<< EXIT SIGNAL: {} ({}) | idx={}",
            self.state.position_side,
            reason,
            exit_idx,
        )

        self.last_exit_idx = exit_idx
        self.state.last_exit_idx = exit_idx
        self.state.save()

        if self.dry_run:
            logger.info("[DRY-RUN] Would close {} position", self.state.position_side)
            self.state.clear()
            return

        side = self.state.position_side

        try:
            self.exchange.cancel_all_orders()
            logger.info("Stop-loss cancelled")
        except Exception as e:
            logger.error("Cancel SL failed: {}", e)

        close_side = "sell" if side == "LONG" else "buy"
        amount = self.state.position_size or self.config["risk"]["order_size_eth"]
        ref_price = self._get_current_price()
        order = self._limit_with_fallback(
            close_side, amount, ref_price, reduce_only=True
        )
        if order is None:
            logger.error("Exit order failed — position NOT cleared, will retry")
        else:
            logger.info("Position closed at ref={:.2f}", ref_price)
            self.state.clear()

    def handle_stop_loss_detected(self) -> None:
        logger.warning(
            "STOP-LOSS TRIGGERED at {:.2f} | Side: {}",
            self.state.stop_loss_price or 0,
            self.state.position_side,
        )
        self.state.clear()
