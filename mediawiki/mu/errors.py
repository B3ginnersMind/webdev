"""
Error handling without dependencies on other mu modules.
Kept separate to avoid circular imports (mu.dataclasses needs error_exit).
"""
import logging
from typing import NoReturn


def error_exit(reason: str, error_code: str = "") -> NoReturn:
    logging.error(reason)
    if error_code:
        logging.error(error_code)
    logging.error("Exiting...")
    quit()
