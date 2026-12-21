"""Logging setup with stream-key redaction."""

from __future__ import annotations

import logging
import logging.handlers
import threading
from collections import deque
from pathlib import Path

_secrets: set[str] = set()
_secrets_lock = threading.Lock()


def register_secret(value: str) -> None:
    value = (value or "").strip()
    if len(value) >= 4:
        with _secrets_lock:
            _secrets.add(value)


def redact(text: str) -> str:
    with _secrets_lock:
        secrets = sorted(_secrets, key=len, reverse=True)
    for s in secrets:
        if s in text:
            text = text.replace(s, "\u2022\u2022\u2022\u2022")
    return text


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        red = redact(msg)
        if red != msg or record.args:
            record.msg = red
            record.args = None
        return True


class MemoryLogHandler(logging.Handler):
    """Keeps recent log lines for the GUI log viewer."""

    def __init__(self, capacity: int = 5000) -> None:
        super().__init__()
        self.lines: deque[str] = deque(maxlen=capacity)
        self.counter = 0
        self.lock_ = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:
            return
        with self.lock_:
            self.lines.append(line)
            self.counter += 1

    def since(self, counter: int) -> tuple[list[str], int]:
        with self.lock_:
            new = self.counter - counter
            if new <= 0:
                return [], self.counter
            items = list(self.lines)[-min(new, len(self.lines)):]
            return items, self.counter


memory_handler = MemoryLogHandler()


def setup_logging(log_dir: Path | None) -> logging.Logger:
    logger = logging.getLogger("multistream")
    if getattr(logger, "_configured", False):
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    flt = RedactFilter()
    memory_handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
    memory_handler.addFilter(flt)
    logger.addHandler(memory_handler)
    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            fh = logging.handlers.RotatingFileHandler(
                log_dir / "multistream.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
            fh.setFormatter(fmt)
            fh.addFilter(flt)
            logger.addHandler(fh)
        except OSError:
            pass
    logger._configured = True  # type: ignore[attr-defined]
    return logger
