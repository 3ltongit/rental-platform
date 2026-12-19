"""Logimi i aplikacionit.

Uvicorn konfiguron vetëm logger-at e vet ("uvicorn.*"); pa këtë, mesazhet INFO të
moduleve tona (p.sh. "u anuluan 3 rezervime", emailet në backend-in "console") s'dilnin
askund. Këtu logger-i "rental" merr një handler në stderr, që në Docker lexohet me
`docker compose logs app`.
"""

import logging
import sys

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class _RentalHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Shenjë që handler-i është shtuar një herë (create_app thirret shumë herë në teste)."""


def configure_logging(level: str) -> None:
    logger = logging.getLogger("rental")
    logger.setLevel(level)
    if not any(isinstance(h, _RentalHandler) for h in logger.handlers):
        handler = _RentalHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(FORMAT))
        logger.addHandler(handler)
