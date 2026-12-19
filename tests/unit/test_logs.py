import logging
from collections.abc import Iterator

import pytest

from rental.core.logs import _RentalHandler, configure_logging


@pytest.fixture
def rental_logger() -> Iterator[logging.Logger]:
    """Logger-i "rental" pa handler-at e testeve të tjera (create_app i shton)."""
    logger = logging.getLogger("rental")
    saved, level = logger.handlers[:], logger.level
    logger.handlers = [h for h in logger.handlers if not isinstance(h, _RentalHandler)]
    yield logger
    logger.handlers, logger.level = saved, level


def test_app_messages_reach_stderr(
    rental_logger: logging.Logger, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pa konfigurim, INFO e moduleve tona (p.sh. emailet "console") s'dilte askund."""
    configure_logging("INFO")
    logging.getLogger("rental.modules.bookings.jobs").info("U anuluan %d rezervime.", 3)
    err = capsys.readouterr().err
    assert "INFO rental.modules.bookings.jobs: U anuluan 3 rezervime." in err


def test_configuring_twice_adds_one_handler(rental_logger: logging.Logger) -> None:
    configure_logging("INFO")
    configure_logging("WARNING")
    assert sum(isinstance(h, _RentalHandler) for h in rental_logger.handlers) == 1
    assert rental_logger.level == logging.WARNING
