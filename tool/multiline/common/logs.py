"""Logging set-up: short progress messages on the console, full detail in run.log.

What goes where:
    console  INFO and above: one line per peril and per stage, warnings and errors.
    run.log  DEBUG and above: the same plus the detail (each LoB fitted, each scenario backtest,
             each year-on-year step), with the time of each message.
"""

import logging
from pathlib import Path

LOGGER_NAME = "multiline"


def get_logger(name=None):
    """Return the package logger, or one of its children (e.g. get_logger("inputs"))."""
    return logging.getLogger(LOGGER_NAME if name is None else f"{LOGGER_NAME}.{name}")


class SafeStreamHandler(logging.StreamHandler):
    """Console handler that never fails on a character the console cannot show (e.g. a
    Windows console in cp1252 and a LoB name in another script): the character becomes '?'."""

    def format(self, record):
        """Format the record; replace the characters the console encoding cannot show by '?'."""
        text = super().format(record)
        encoding = getattr(self.stream, "encoding", None)
        if encoding:
            try:
                text.encode(encoding)
            except (UnicodeEncodeError, LookupError):
                try:
                    text = text.encode(encoding, "replace").decode(encoding)
                except LookupError:
                    pass
        return text


class ConsoleFormatter(logging.Formatter):
    """Progress messages (INFO) as they are; warnings and errors keep their level in front, so that
    they stand out in the console."""

    def format(self, record):
        message = super().format(record)
        return message if record.levelno == logging.INFO else f"{record.levelname:<7} {message}"


def setup_logging(log_file=None):
    """Send INFO messages to the console and DEBUG messages to log_file (if given)."""
    logger = get_logger()
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    # Replace only the handlers installed by a previous call (keep foreign ones, e.g. tests)
    for handler in [h for h in logger.handlers if getattr(h, "_multiline_handler", False)]:
        logger.removeHandler(handler)
        handler.close()

    console = SafeStreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(ConsoleFormatter("%(message)s"))
    console._multiline_handler = True
    logger.addHandler(console)

    if log_file is not None:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s"))
        file_handler._multiline_handler = True
        logger.addHandler(file_handler)
    return logger


def close_logging():
    """Close and detach the handlers installed by setup_logging (releases run.log)."""
    logger = get_logger()
    for handler in [h for h in logger.handlers if getattr(h, "_multiline_handler", False)]:
        logger.removeHandler(handler)
        handler.close()


def log_issues(logger, title, log):
    """Errors then warnings of an IssueLog in the run log, each line prefixed by title."""
    for issue in log.errors:
        logger.error(f"{title}: {issue.describe()}")
    for issue in log.warnings:
        logger.warning(f"{title}: {issue.describe()}")
