"""OpenTelemetry tracing — opt-in.

Why opt-in: most dev environments don't have a collector, and starting
an OTLP exporter with no destination just adds noise (connection
retries every 30s). Default `OTEL_ENABLED=false` keeps init_tracing a
no-op and `get_tracer` returns a noop tracer. Set `OTEL_ENABLED=true`
in production and the SDK exports to the OTLP endpoint named by
`OTEL_EXPORTER_OTLP_ENDPOINT` (default http://localhost:4317 gRPC).

We also instrument:
- FastAPI (HTTP server spans)
- SQLAlchemy (DB query spans)
- httpx (outbound calls — used by OpenAI/Anthropic wrappers)

The instrumentation libraries ship their own auto-instrumentation
hooks; we just need to call them once at app boot. The `_initialized`
guard makes this idempotent (FastAPI boot + Celery worker boot
both call init_tracing; only the first actually wires the providers).

For tests we expose a module-level `get_tracer(name, version=...)` so
test code can fetch the same tracer the rest of the app uses. When
OTEL is disabled, get_tracer returns opentelemetry's noop tracer —
spans created on it are no-ops and cost nothing.
"""
from __future__ import annotations

import logging
import os
import threading

from backend.app.config import settings

logger = logging.getLogger(__name__)

_initialized = False
_provider = None
_init_lock = threading.Lock()


def init_tracing() -> None:
    """Set up the OpenTelemetry SDK with an OTLP exporter.

    Idempotent: safe to call multiple times (from FastAPI boot, from
    Celery worker boot, from test fixtures). No-op when
    `OTEL_ENABLED` is false.

    Env:
    - OTEL_ENABLED          : "true" / "1" enables tracing; default off
    - OTEL_SERVICE_NAME     : service name in span attributes (default "auto-post")
    - OTEL_EXPORTER_OTLP_ENDPOINT : default "http://localhost:4317"
    - OTEL_EXPORTER_OTLP_PROTOCOL : "grpc" (default) | "http/protobuf"
    """
    global _initialized
    with _init_lock:
        if _initialized:
            return
        if not getattr(settings, "otel_enabled", False):
            _initialized = True  # we marked "boot attempted" — no-op
            logger.debug("otel: disabled (set OTEL_ENABLED=true to enable)")
            return
        try:
            from opentelemetry import trace
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

            service_name = getattr(settings, "otel_service_name", "auto-post")
            endpoint = os.getenv(
                "OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317"
            )

            resource = Resource.create({"service.name": service_name})
            provider = TracerProvider(resource=resource)
            exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            trace.set_tracer_provider(provider)
            globals()["_provider"] = provider

            # Auto-instrument known libraries. These are no-ops if the
            # library isn't installed.
            try:
                from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
                FastAPIInstrumentor().instrument()
            except ImportError:
                pass
            try:
                from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
                SQLAlchemyInstrumentor().instrument(engine=settings.db_engine)
            except (ImportError, AttributeError):
                pass
            try:
                from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
                HTTPXClientInstrumentor().instrument()
            except ImportError:
                pass
            _initialized = True
            logger.info("otel: enabled -> %s (service=%s)", endpoint, service_name)
        except Exception as exc:
            # Never let OTel init failures crash the app. Log and fall
            # through to noop so the rest of the system works.
            logger.warning("otel: init failed (%s) — falling back to noop", exc)
            _initialized = True


def get_tracer(name: str, version: str | None = None):
    """Return an OpenTelemetry tracer for `name`. Returns a noop tracer
    if init_tracing hasn't wired the SDK (or OTEL is disabled).

    Always returns a real `opentelemetry.trace.Tracer` object so callers
    can use `tracer.start_as_current_span(...)` unconditionally.
    """
    from opentelemetry import trace
    return trace.get_tracer(name, version)
