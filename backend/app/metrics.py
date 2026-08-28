"""Lightweight Prometheus-compatible /metrics endpoint.

Why hand-rolled: pulling in prometheus_client adds ~30 transitive deps
and 200kB. The metrics this app needs (HTTP request count/duration,
publish tasks, DB row counts) fit in a single dict + a serialiser that
emits the OpenMetrics text format. If/when we need histograms with
quantiles, switch to prometheus_client.

Format: each metric exposes TYPE + HELP, then samples:
    # HELP metric_name description
    # TYPE metric_name counter
    metric_name{label="x"} 42

The /metrics endpoint emits all known metrics. Other modules bump
counters via the module-level `metrics` object (see below).
"""
from __future__ import annotations

import threading
import time
from typing import Any

# ---------------------------------------------------------------------------
# Metric primitives
# ---------------------------------------------------------------------------
class Counter:
    """Monotonically increasing sample, optionally labelled.

    Labels are kept as a dict-of-dicts so the first `inc("a")` creates
    a {'a': 0} entry. Thread-safe via the module-level lock.
    """
    def __init__(self, name: str, help: str) -> None:
        self.name = name
        self.help = help
        self._values: dict[tuple[tuple[str, str], ...], float] = {}
        self._lock = threading.Lock()

    def inc(self, amount: float = 1.0, **labels: Any) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._values[key] = self._values.get(key, 0.0) + amount

    def render(self) -> str:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        with self._lock:
            for labels, value in sorted(self._values.items()):
                if labels:
                    label_str = ",".join(f'{k}="{v}"' for k, v in labels)
                    out.append(f"{self.name}{{{label_str}}} {value}")
                else:
                    out.append(f"{self.name} {value}")
        return "\n".join(out)


class Gauge:
    """Point-in-time sample (goes up AND down)."""
    def __init__(self, name: str, help: str) -> None:
        self.name = name
        self.help = help
        self._values: dict[tuple[tuple[str, str], ...], float] = {}
        self._lock = threading.Lock()

    def set(self, value: float, **labels: Any) -> None:
        key = tuple(sorted(labels.items()))
        with self._lock:
            self._values[key] = value

    def render(self) -> str:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} gauge"]
        with self._lock:
            for labels, value in sorted(self._values.items()):
                if labels:
                    label_str = ",".join(f'{k}="{v}"' for k, v in labels)
                    out.append(f"{self.name}{{{label_str}}} {value}")
                else:
                    out.append(f"{self.name} {value}")
        return "\n".join(out)


class Histogram:
    """Bucketed histogram. Approximation good enough for SLI dashboards."""
    BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

    def __init__(self, name: str, help: str) -> None:
        self.name = name
        self.help = help
        self._lock = threading.Lock()
        # _counts[(labels_tuple, bucket_upper)] = cumulative count
        self._counts: dict[tuple[tuple[tuple[str, str], ...], float], int] = {}
        self._sums: dict[tuple[tuple[str, str], ...], float] = {}
        self._totals: dict[tuple[tuple[str, str], ...], int] = {}

    def observe(self, value: float, **labels: Any) -> None:
        labels_t = tuple(sorted(labels.items()))
        with self._lock:
            self._totals[labels_t] = self._totals.get(labels_t, 0) + 1
            self._sums[labels_t] = self._sums.get(labels_t, 0.0) + value
            for bucket in self.BUCKETS:
                if value <= bucket:
                    key = (labels_t, bucket)
                    self._counts[key] = self._counts.get(key, 0) + 1

    def render(self) -> str:
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        with self._lock:
            for labels_t, total in sorted(self._totals.items()):
                cumulative: list[str] = []
                for bucket in self.BUCKETS:
                    count = self._counts.get((labels_t, bucket), 0)
                    label_str = f'le="{bucket}"'
                    if labels_t:
                        label_str += "," + ",".join(f'{k}="{v}"' for k, v in labels_t)
                    cumulative.append(f"{self.name}_bucket{{{label_str}}} {count}")
                label_str_inf = 'le="+Inf"'
                if labels_t:
                    label_str_inf += "," + ",".join(f'{k}="{v}"' for k, v in labels_t)
                cumulative.append(f"{self.name}_bucket{{{label_str_inf}}} {total}")
                cumulative.append(
                    f"{self.name}_sum{{{','.join(f'{k}=\"{v}\"' for k, v in labels_t)}}} {self._sums[labels_t]:.6f}"
                )
                cumulative.append(
                    f"{self.name}_count{{{','.join(f'{k}=\"{v}\"' for k, v in labels_t)}}} {total}"
                )
                out.extend(cumulative)
        return "\n".join(out)


# ---------------------------------------------------------------------------
# Module-level registry (one set of metrics, thread-safe)
# ---------------------------------------------------------------------------
class _Registry:
    def __init__(self) -> None:
        self.http_requests_total = Counter(
            "http_requests_total",
            "Total HTTP requests handled, labelled by method/path/status.",
        )
        self.http_request_duration_seconds = Histogram(
            "http_request_duration_seconds",
            "HTTP request duration in seconds, labelled by method/path.",
        )
        self.publish_tasks_total = Counter(
            "publish_tasks_total",
            "Celery publish task invocations, labelled by task and outcome.",
        )
        self.rate_limited_total = Counter(
            "rate_limited_total",
            "Requests rejected by the rate limiter (slowapi 429s).",
        )
        self.csrf_rejected_total = Counter(
            "csrf_rejected_total",
            "Requests rejected by CSRF verification.",
        )
        self.app_start_time = Gauge(
            "app_start_time_seconds",
            "Unix epoch when the FastAPI app started.",
        )
        self.db_rows = Gauge(
            "db_rows",
            "Approximate row count per table.",
        )
        self.ai_cost_usd_total = Counter(
            "ai_cost_usd_total",
            "Cumulative USD billed to OpenAI/Anthropic per model per tenant. "
            "Use the rate of this counter to compute daily burn rate.",
        )
        self.ai_cost_usd_total = Counter(
            "ai_cost_usd_total",
            "AI spend in USD, labelled by model and tenant. Used to plot "
            "daily burn rate and trigger the daily-cap guard.",
        )

    def render(self) -> str:
        """Emit all metrics in OpenMetrics text format."""
        parts = [
            self.http_requests_total.render(),
            self.http_request_duration_seconds.render(),
            self.publish_tasks_total.render(),
            self.rate_limited_total.render(),
            self.csrf_rejected_total.render(),
            self.app_start_time.render(),
            self.db_rows.render(),
            self.ai_cost_usd_total.render(),
        ]
        return "\n".join(parts) + "\n"


# Module-level singleton — import as `from backend.app.metrics import metrics`.
metrics = _Registry()
metrics.app_start_time.set(time.time())


# Module-level aliases for callers that do `from backend.app import metrics`
# and expect to read the counter directly (e.g. tests that snapshot
# `metrics.ai_cost_usd_total`). Both spellings reach the same Counter
# object so the counter values stay consistent.
http_requests_total = metrics.http_requests_total
http_request_duration_seconds = metrics.http_request_duration_seconds
publish_tasks_total = metrics.publish_tasks_total
rate_limited_total = metrics.rate_limited_total
csrf_rejected_total = metrics.csrf_rejected_total
app_start_time = metrics.app_start_time
db_rows = metrics.db_rows
ai_cost_usd_total = metrics.ai_cost_usd_total


# ---------------------------------------------------------------------------
# FastAPI middleware — auto-record request count + duration.
# ---------------------------------------------------------------------------
def install_middleware(app) -> None:
    """Attach a Starlette middleware that times every request and bumps
    the http_requests_total counter.

    Skip /metrics itself to avoid recursive self-scrape loops.
    """
    import time

    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request

    class _MetricsMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            if request.url.path == "/metrics":
                return await call_next(request)
            start = time.perf_counter()
            response = await call_next(request)
            elapsed = time.perf_counter() - start
            # Use the route's path template (e.g. /api/v1/content/articles)
            # not the raw path — raw paths have UUIDs that explode cardinality.
            route = request.scope.get("route")
            path = getattr(route, "path", request.url.path)
            metrics.http_requests_total.inc(
                method=request.method,
                path=path,
                status=str(response.status_code),
            )
            metrics.http_request_duration_seconds.observe(
                elapsed,
                method=request.method,
                path=path,
            )
            return response

    app.add_middleware(_MetricsMiddleware)
