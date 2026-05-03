#!/usr/bin/env python3
"""
ETH Perpetual Contract Trading Bot
Strategy: Supertrend + DEMA Tunnel
Exchange: Binance Futures (testnet)
"""

import argparse
import signal
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

from bot.logger import setup_logging
from bot.runner import BotRunner


def main() -> None:
    parser = argparse.ArgumentParser(description="ETH Perpetual Trading Bot")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch data and evaluate signals without placing orders",
    )
    args = parser.parse_args()

    load_dotenv()

    config_path = Path(__file__).parent / "config" / "settings.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    setup_logging(config["logging"])

    runner = BotRunner(config, dry_run=args.dry_run)

    def handle_shutdown(sig, frame):
        runner.shutdown()

    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    runner.run()


if __name__ == "__main__":
    main()
