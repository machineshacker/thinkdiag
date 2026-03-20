"""Debug logging infrastructure for think-diag."""

import functools
import logging
import time
from pathlib import Path

logger = logging.getLogger("think_diag")

DEBUG_LOG_FILE = Path("think-diag-debug.log")


def setup_debug_logging() -> None:
    """Configure file-based debug logging."""
    handler = logging.FileHandler(DEBUG_LOG_FILE, mode="w")
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    formatter.default_msec_format = "%s.%03d"
    handler.setFormatter(formatter)
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    logger.debug("Debug logging enabled — writing to %s", DEBUG_LOG_FILE.resolve())


def log_calls(fn):
    """Decorator that logs function entry with arguments and exit/exception."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        def _short_repr(v):
            r = repr(v)
            return r[:200] + "..." if len(r) > 200 else r

        arg_parts = [_short_repr(a) for a in args]
        arg_parts += [f"{k}={_short_repr(v)}" for k, v in kwargs.items()]
        call_str = f"{fn.__qualname__}({', '.join(arg_parts)})"
        logger.debug("CALL %s", call_str)
        try:
            result = fn(*args, **kwargs)
            result_repr = repr(result)
            if len(result_repr) > 200:
                result_repr = result_repr[:200] + "..."
            logger.debug("RETURN %s -> %s", fn.__qualname__, result_repr)
            return result
        except Exception as exc:
            logger.debug("EXCEPTION %s raised %r", fn.__qualname__, exc)
            raise

    return wrapper
