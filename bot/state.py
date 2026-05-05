import json
import os
from dataclasses import dataclass, asdict
from typing import Literal

from loguru import logger


@dataclass
class KeyBarData:
    timestamp: str
    high: float
    low: float
    close: float
    tunnel_up: float
    tunnel_dn: float


class BotState:
    def __init__(self, state_file: str = "data/state.json"):
        self.state_file = state_file
        self.position_side: Literal["LONG", "SHORT", None] = None
        self.key_bar: KeyBarData | None = None
        self.stop_loss_price: float | None = None
        self.entry_timestamp: str | None = None
        self.entry_idx: int | None = None
        self.position_size: float | None = None  # ETH
        self.last_exit_idx: int | None = None

    @property
    def entry_price(self) -> float | None:
        """Convenience: entry price from key_bar.close. None if no position."""
        if self.key_bar is not None:
            return self.key_bar.close
        return None

    def is_in_position(self) -> bool:
        return self.position_side is not None

    def record_entry(
        self,
        side: str,
        key_bar: KeyBarData,
        stop_loss_price: float,
        entry_idx: int,
        position_size: float = 0.0,
    ) -> None:
        self.position_side = side  # type: ignore[assignment]
        self.key_bar = key_bar
        self.stop_loss_price = stop_loss_price
        self.entry_timestamp = key_bar.timestamp
        self.entry_idx = entry_idx
        self.position_size = position_size
        self.save()

    def clear(self) -> None:
        self.position_side = None
        self.key_bar = None
        self.stop_loss_price = None
        self.entry_timestamp = None
        self.entry_idx = None
        self.position_size = None
        self.save()

    def save(self) -> None:
        data = {
            "position_side": self.position_side,
            "key_bar": asdict(self.key_bar) if self.key_bar else None,
            "stop_loss_price": self.stop_loss_price,
            "entry_timestamp": self.entry_timestamp,
            "entry_idx": self.entry_idx,
            "position_size": self.position_size,
            "last_exit_idx": self.last_exit_idx,
        }
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.state_file)

    def load(self) -> None:
        if not os.path.exists(self.state_file):
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError, ValueError) as e:
            logger.warning("State file corrupted ({}), resetting to clean state", e)
            # Try loading the .tmp backup if it exists
            tmp = self.state_file + ".tmp"
            if os.path.exists(tmp):
                try:
                    with open(tmp, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    logger.info("Recovered state from .tmp backup")
                except Exception:
                    logger.warning("Backup also corrupted, starting fresh")
                    return
            else:
                return
        self.position_side = data.get("position_side")
        if data.get("key_bar"):
            self.key_bar = KeyBarData(**data["key_bar"])
        self.stop_loss_price = data.get("stop_loss_price")
        self.entry_timestamp = data.get("entry_timestamp")
        self.entry_idx = data.get("entry_idx")
        self.position_size = data.get("position_size")
        self.last_exit_idx = data.get("last_exit_idx")

    def cross_validate_with_exchange(self, exchange_position: dict | None) -> bool:
        if self.is_in_position() and exchange_position is None:
            logger.warning(
                "State says {} but exchange has no position — stop-loss triggered while offline",
                self.position_side,
            )
            self.clear()
            return True
        if not self.is_in_position() and exchange_position is not None:
            logger.warning(
                "Exchange has unexpected {} position ({} contracts) — manual intervention?",
                exchange_position.get("side"),
                exchange_position.get("size"),
            )
            return False
        if (
            self.is_in_position()
            and exchange_position is not None
            and self.position_side != exchange_position.get("side")
        ):
            logger.warning(
                "Side mismatch: state={}, exchange={}",
                self.position_side,
                exchange_position.get("side"),
            )
            self.clear()
            return True
        return False
