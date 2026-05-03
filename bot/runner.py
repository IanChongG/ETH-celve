import time
from datetime import datetime, timedelta

from loguru import logger

from bot.exchange import ExchangeClient
from bot.indicators import compute_all_indicators
from bot.strategy import (
    evaluate_entry_conditions,
    evaluate_exit_conditions,
    check_stop_loss_hit,
    indicator_columns_ready,
)
from bot.state import BotState
from bot.executor import OrderExecutor


class BotRunner:
    def __init__(self, config: dict, dry_run: bool = False):
        self.config = config
        self.exchange = ExchangeClient(config)
        self.state = BotState()
        self.state.load()
        self._startup_clear_stale_state()
        self.executor = OrderExecutor(self.exchange, self.state, config)
        self.executor.dry_run = dry_run
        self.last_processed_ts: int | None = None
        self._shutdown_requested = False
        self._hooks: dict[str, callable] = {}

        if not self.executor.dry_run:
            self._validate_startup()

    # ── Event hook system for WebSocket / UI integration ──────────────

    def set_event_hooks(self, **hooks) -> None:
        """Register event callbacks. Supported keys:
        on_bar, on_signal, on_position_open, on_position_close, on_log, on_status.
        Hooks receive a dict payload. Exceptions in hooks are silently caught.
        """
        self._hooks = hooks

    def _emit(self, event_type: str, data: dict) -> None:
        """Dispatch an event to the registered hook, if any."""
        hook = self._hooks.get(event_type) or self._hooks.get(f"on_{event_type}")
        if hook is None:
            return
        try:
            hook(data)
        except Exception as e:
            logger.warning("Hook {} failed: {}", event_type, e)

    def _startup_clear_stale_state(self) -> None:
        """Clear state.json if position is stale (>24h old)."""
        if not self.state.is_in_position():
            return
        ts_str = self.state.entry_timestamp
        if not ts_str:
            self.state.clear()
            logger.info("Startup: cleared state (no entry timestamp)")
            return
        try:
            entry_time = datetime.fromisoformat(ts_str)
            if datetime.now() - entry_time > timedelta(hours=24):
                logger.warning("Startup: clearing stale state from {}", ts_str)
                self.state.clear()
        except ValueError:
            logger.warning("Startup: clearing state (invalid timestamp)")
            self.state.clear()

    def _validate_startup(self) -> None:
        """Verify exchange connection and balance on startup."""
        try:
            balance = self.exchange.get_balance("USDT")
            logger.info("Startup: balance={:.2f} USDT", balance)
            if balance < 10.0:
                logger.warning("Startup: low balance ({:.2f} USDT)", balance)

            pos = self.exchange.fetch_current_position()
            self.state.cross_validate_with_exchange(pos)
            if self.state.is_in_position() and pos:
                logger.info(
                    "Resumed {} position | SL={:.2f}",
                    self.state.position_side,
                    self.state.stop_loss_price,
                )
        except Exception as e:
            logger.warning("Startup validation incomplete: {}", e)

    def run(self) -> None:
        poll = self.config["runner"]["poll_interval_seconds"]
        lookback = self.config["runner"]["lookback_candles"]

        logger.info(
            "Bot started | Symbol={} | TF={} | Dry-run={}",
            self.config["exchange"]["symbol"],
            self.config["exchange"]["timeframe"],
            self.executor.dry_run,
        )

        while not self._shutdown_requested:
            try:
                df = self.exchange.fetch_ohlcv(limit=lookback)
                df = compute_all_indicators(df, self.config)

                if not indicator_columns_ready(df, self.config):
                    logger.debug("Indicators not ready — waiting for more data")
                    self._sleep(poll)
                    continue

                closed_idx = len(df) - 2
                bar = df.iloc[closed_idx]
                st_cols = [c for c in df.columns if c.startswith("SUPERTd_")]
                st_val_col = (
                    st_cols[0].replace("SUPERTd_", "SUPERT_") if st_cols else ""
                )
                self._emit(
                    "bar",
                    {
                        "time": str(bar.name),
                        "open": float(bar["open"]),
                        "high": float(bar["high"]),
                        "low": float(bar["low"]),
                        "close": float(bar["close"]),
                        "volume": float(bar.get("volume", 0)),
                        "tunnel_up": float(bar.get("tunnel_up", 0)),
                        "tunnel_dn": float(bar.get("tunnel_dn", 0)),
                        "st_value": float(bar[st_val_col])
                        if st_val_col and st_val_col in bar.index
                        else 0,
                        "st_dir": int(bar[st_cols[0]]) if st_cols else 0,
                    },
                )
                bar_ts = df.index[closed_idx]
                bar_ts_ms = int(bar_ts.timestamp() * 1000)

                if bar_ts_ms == self.last_processed_ts:
                    self._sleep(poll)
                    continue

                # Cross-validate with exchange
                if not self.executor.dry_run:
                    try:
                        exchange_pos = self.exchange.fetch_current_position()
                        changed = self.state.cross_validate_with_exchange(exchange_pos)
                        if changed and not self.state.is_in_position():
                            self.executor.last_exit_idx = closed_idx
                            self.state.last_exit_idx = closed_idx
                            self.state.save()
                    except Exception as e:
                        logger.warning("Could not fetch position: {}", e)

                # Entry / Exit evaluation
                if not self.state.is_in_position():
                    if self.executor.is_in_cooldown(closed_idx):
                        self._log_status(df, closed_idx)
                        self.last_processed_ts = bar_ts_ms
                        self._sleep(poll)
                        continue

                    signal_entry = evaluate_entry_conditions(
                        df, closed_idx, self.config
                    )
                    if signal_entry:
                        self._emit(
                            "signal",
                            {
                                "side": signal_entry.side,
                                "price": signal_entry.key_bar.close,
                                "timestamp": str(bar.name),
                                "sl": signal_entry.stop_loss_price,
                            },
                        )
                        self.executor.enter_position(signal_entry, entry_idx=closed_idx)
                        if self.state.is_in_position():
                            self._emit(
                                "position_open",
                                {
                                    "side": self.state.position_side,
                                    "entry_price": signal_entry.key_bar.close,
                                    "size": self.state.position_size,
                                    "sl": signal_entry.stop_loss_price,
                                },
                            )
                            self.state.save()
                else:
                    entry_idx = self.state.entry_idx or 0
                    sl = self.state.stop_loss_price or 0
                    side = self.state.position_side or ""

                    if check_stop_loss_hit(df, entry_idx, closed_idx, side, sl):
                        logger.warning(
                            "Stop-loss breached bars {}-{}", entry_idx, closed_idx
                        )
                        self.executor.exit_position("STOP_LOSS", exit_idx=closed_idx)
                        self._emit(
                            "position_close",
                            {
                                "reason": "STOP_LOSS",
                                "pnl": 0,  # unknown until exchange confirms
                            },
                        )
                        self.last_processed_ts = bar_ts_ms
                        self._sleep(poll)
                        continue

                    exit_signal = evaluate_exit_conditions(
                        df, closed_idx, side, self.config
                    )
                    if exit_signal:
                        self.executor.exit_position(
                            exit_signal.reason, exit_idx=closed_idx
                        )
                        self._emit(
                            "position_close",
                            {
                                "reason": exit_signal.reason,
                                "pnl": 0,
                            },
                        )

                self._log_status(df, closed_idx)
                self.last_processed_ts = bar_ts_ms

            except Exception as e:
                logger.exception("Error in main loop: {}", e)

            self._sleep(poll)

        logger.info("Bot stopped")

    def _log_status(self, df, idx: int) -> None:
        bar = df.iloc[idx]
        st_cols = [c for c in df.columns if c.startswith("SUPERTd_")]
        st_dir = int(bar[st_cols[0]]) if st_cols else 0
        st_label = "U" if st_dir == 1 else ("D" if st_dir == -1 else "-")
        pos = self.state.position_side or "NONE"
        cd = " [CD]" if self.executor.is_in_cooldown(idx) else ""
        log_msg = (
            "[{}] {} | C={:.2f} | T_up={:.2f} | T_dn={:.2f} | ST={} | POS={}{}".format(
                bar.name.strftime("%Y-%m-%d %H:%M"),
                bar.name.strftime("%H:%M"),
                float(bar["close"]),
                float(bar["tunnel_up"]),
                float(bar["tunnel_dn"]),
                st_label,
                pos,
                cd,
            )
        )
        logger.info(log_msg)
        self._emit(
            "log",
            {
                "level": "INFO",
                "msg": log_msg,
                "time": bar.name.strftime("%Y-%m-%d %H:%M:%S"),
            },
        )

    def _sleep(self, seconds: int) -> None:
        for _ in range(seconds):
            if self._shutdown_requested:
                break
            time.sleep(1)

    def set_dry_run(self, enabled: bool) -> None:
        self.executor.dry_run = enabled

    def shutdown(self) -> None:
        logger.info("Shutdown requested...")
        self._shutdown_requested = True
