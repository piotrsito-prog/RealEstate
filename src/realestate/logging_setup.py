"""Logi: plik z rotacją + konsola, z maskowaniem sekretów (OPS-04, CFG-03)."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILE = "realestate.log"
FORMAT = "ts=%(asctime)s level=%(levelname)s logger=%(name)s msg=%(message)s"
MASK = "***"


class SecretMaskingFilter(logging.Filter):
    """Podmienia wartości sekretów w treści rekordu na `***`."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        # najdłuższe najpierw, żeby sekret będący fragmentem innego nie zostawił resztek
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        msg = record.getMessage()
        for s in self._secrets:
            msg = msg.replace(s, MASK)
        record.msg, record.args = msg, None
        return True


def setup_logging(
    log_dir: Path | None, secrets: Iterable[str] = (), level: int = logging.INFO
) -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    root.setLevel(level)

    masking = SecretMaskingFilter(secrets)
    fmt = logging.Formatter(FORMAT)

    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    console.setFormatter(fmt)
    console.addFilter(masking)
    root.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            log_dir / LOG_FILE, maxBytes=5_000_000, backupCount=5, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        fh.addFilter(masking)
        root.addHandler(fh)
