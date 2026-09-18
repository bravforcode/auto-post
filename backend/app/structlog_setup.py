"""Structured logging — JSON in prod, console-pretty in dev.

Why structlog: 2 reasons over stdlib logging:
1. JSON output plays well with Loki/Elasticsearch/Datadog — no regex
   parsing of free-form log lines.
2. Context binding: `log.bind(request_id=...).info("...")` propagates
   fields down the call chain without manual argument threading.
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Any

import structlog


def configure_logging(env: str) -> None:
    """Install structlog + stdlib bridge.

    Production: JSON lines to stdout (12-factor: container stdout).
    Development: key=value with colour (when stderr is a TTY).
    """
    is_dev = env == "development"
    default_level = logging.DEBUG if is_dev else logging.INFO
    requested_level = os.getenv("LOG_LEVEL", "").strip().upper()
    log_level = getattr(logging, requested_level, default_level)
    if not isinstance(log_level, int):
        log_level = default_level

    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        timestamper,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if is_dev:
        renderer: Any = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())
    else:
        # JSON: keep the keys stable so log shippers can index them.
        renderer = structlog.processors.JSONRenderer()

    # PrintLoggerFactory writes directly to stdout via the final processor
    # in the chain — using stdlib LoggerFactory would route through the
    # handler below and double-render (we observed the JSON wrapped in
    # another JSON envelope).
    structlog.configure(
        processors=shared_processors + [renderer],
        wrapper_class=structlog.make_filtering_bound_logger(
            log_level
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    # Wire stdlib logging (uvicorn, sqlalchemy) through structlog so the
    # JSON renderer applies to everything that prints to stdout.
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared_processors,
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                renderer,
            ],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(log_level)
