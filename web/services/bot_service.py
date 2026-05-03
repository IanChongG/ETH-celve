"""Bot runner thread wrapper with event queue for WebSocket integration."""

import queue
import threading

from bot.runner import BotRunner


class BotService:
    """Wraps BotRunner in a daemon thread, bridging to async Web via queue.Queue."""

    def __init__(self, config: dict):
        self._config = config
        self._runner: BotRunner | None = None
        self._thread: threading.Thread | None = None
        self._event_queue: queue.Queue = queue.Queue(maxsize=2000)
        self._running = False
        self._dry_run = False

    # ── lifecycle ─────────────────────────────────────────────────────

    def is_running(self) -> bool:
        return self._running

    def start(self, dry_run: bool = False) -> None:
        """Launch BotRunner in a daemon thread with event hooks wired to queue."""
        if self._running:
            return
        self._dry_run = dry_run
        self._runner = BotRunner(self._config, dry_run=dry_run)
        self._runner.set_event_hooks(
            on_bar=lambda d: self._push_event("bar", d),
            on_signal=lambda d: self._push_event("signal", d),
            on_position_open=lambda d: self._push_event("position_open", d),
            on_position_close=lambda d: self._push_event("position_close", d),
            on_log=lambda d: self._push_event("log", d),
            on_status=lambda d: self._push_event("status", d),
        )
        self._thread = threading.Thread(target=self._runner.run, daemon=True)
        self._running = True
        self._thread.start()

    def stop(self) -> None:
        """Request shutdown and wait for thread to finish."""
        if not self._running:
            return
        if self._runner:
            self._runner.shutdown()
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=15)

    # ── event queue ────────────────────────────────────────────────────

    def _push_event(self, event_type: str, data: dict) -> None:
        """Push an event dict into the thread-safe queue. Non-blocking."""
        try:
            self._event_queue.put_nowait({"type": event_type, "data": data})
        except queue.Full:
            pass  # drop if queue is full (slow consumer)

    def get_events(self) -> list[dict]:
        """Drain all pending events from the queue. Called from async WebSocket loop."""
        events: list[dict] = []
        while True:
            try:
                events.append(self._event_queue.get_nowait())
            except queue.Empty:
                break
        return events

    # ── status ─────────────────────────────────────────────────────────

    def get_status(self) -> dict:
        """Return current bot status for API response."""
        if self._runner and self._runner.state:
            pos = self._runner.state.position_side
            return {
                "running": self._running,
                "dry_run": self._dry_run,
                "position": {
                    "side": pos,
                    "size": self._runner.state.position_size,
                    "stop_loss": self._runner.state.stop_loss_price,
                    "entry_idx": self._runner.state.entry_idx,
                }
                if pos
                else None,
                "balance": 0.0,
                "last_bar_ts": None,
            }
        return {
            "running": self._running,
            "dry_run": self._dry_run,
            "position": None,
            "balance": 0.0,
            "last_bar_ts": None,
        }
