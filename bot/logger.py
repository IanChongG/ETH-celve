import sys
from loguru import logger


def setup_logging(config: dict) -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        level=config["level"],
        colorize=True,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <level>{message}</level>",
    )
    logger.add(
        config["file"],
        level=config["level"],
        rotation=config["rotation"],
        retention=config["retention"],
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {message}",
        encoding="utf-8",
    )
