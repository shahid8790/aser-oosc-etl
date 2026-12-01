"""One logger for every step: prints to the console and writes logs/<step>_<time>.log."""
import logging
import os
from datetime import datetime
from pathlib import Path


def get_logger(step: str) -> logging.Logger:
    log_dir = Path(os.getenv("LOG_DIR", "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(step)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%H:%M:%S")
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    file = logging.FileHandler(log_dir / f"{step}_{datetime.now():%Y%m%d_%H%M%S}.log", encoding="utf-8")
    file.setFormatter(fmt)
    logger.addHandler(console)
    logger.addHandler(file)
    logger.propagate = False
    return logger
