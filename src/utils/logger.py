"""
src/utils/logger.py — Centralised Logging Setup
=================================================
Call setup_logger() once at the top of each script.
Logs to both console (INFO) and a timestamped file (DEBUG).
"""

import logging
import os
from datetime import datetime


def setup_logger(script_name: str, log_dir: str = "logs") -> logging.Logger:
    """
    Configure and return a named logger that writes to console + file.

    Args:
        script_name: Used as logger name and log filename prefix.
        log_dir:     Directory where log files are created.

    Returns:
        Configured Logger instance.

    Example:
        logger = setup_logger("inventory", cfg["project"]["log_dir"])
        logger.info("Starting inventory scan…")
    """
    os.makedirs(log_dir, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(log_dir, f"{script_name}_{timestamp}.log")

    logger = logging.getLogger(script_name)
    logger.setLevel(logging.DEBUG)

    # Avoid adding duplicate handlers if called multiple times
    if logger.handlers:
        return logger

    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler — INFO and above
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)

    # File handler — DEBUG and above (full detail)
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)

    logger.addHandler(console)
    logger.addHandler(file_handler)

    logger.info(f"[logger] Log file: {log_file}")
    return logger
