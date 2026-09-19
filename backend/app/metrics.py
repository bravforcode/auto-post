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

import logging
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Redis helper for multi-worker aggregation
# ---------------------------------------------------------------------------
def _redis_client_sync():
    """Return a sync Redis client if REDIS_URL is configured, else None.

    The sync client is used from the Counter.inc() path, which is
    synchronous (Celery tasks, request handlers). We create a new
    short-lived client per call rather than caching a global sync
    client, because the call site may be in a Celery worker and the
    API process is a different OS process — a cached client from fork
    would hold a stale socket. The overhead is one TCP handshake per
    inc(), which is acceptable for the low-cardinality counters we
    track (publish_tasks_total is a few incr/s at most).
    """
    try:
        import os

        # A Settings localhost default is not an operator opt-in. Without this
        # distinction every development request pays a socket timeout when
        # Redis is absent. Production startup requires REDIS_URL explicitly.
        url = os.getenv("REDIS_URL") or ""
        if not url.startswith("redis"):
            # Also try CELERY_BROKER_URL as a fallback — the prod
            # compose sets CELERY_BROKER_URL=redis://redis:6379/1 but
            # may leave REDIS_URL unset.
            url = os.getenv("CELERY_BROKER_URL") or ""
            if not url.startswith("redis"):
                return None
            # Use DB 5 for metrics to avoid colliding with broker DB 1/2
            from urllib.parse import urlparse, urlunparse

            p = urlparse(url)
            url = urlunparse((p.scheme, p.netloc, "/5", "", "", ""))
        import redis as _redis

        return _redis.Redis.from_url(url, decode_responses=True, socket_timeout=0.5)
    except Exception as exc:  # redis not installed, bad URL, etc.
        logger.debug("redis sync client unavailable: %s", exc)
        return None


def _labels_key(labels: tuple[tuple[str, str], ...]) -> str:
    """Serialize a sorted label tuple to a stable string for use as a
    Redis hash field. Empty labels → ''."""
    if not labels:
        return ""
    return ",".join(f"{k}={v}" for k, v in labels)


def _parse_labels_key(key: str) -> tuple[tuple[str, str], ...]:
    if not key:
        return ()
    out: list[tuple[str, str]] = []
    for part in key.split(","):
        if "=" in part:
            k, _, v = part.partition("=")
            out.append((k, v))
    return tuple(sorted(out))

# ---------------------------------------------------------------------------
# Metric primitives
# ---------------------------------------------------------------------------
class Counter:
    """Monotonically increasing sample, optionally labelled.

    Labels are kept as a dict-of-dicts so the first `inc("a")` creates
    a {'a': 0} entry. Thread-safe via the module-level lock.

    Multi-worker note: when a REDIS_URL is configured, inc() also does
    HINCRBYFLOAT on a Redis hash `metrics:{name}` so increments from
    Celery workers are visible to the API process's /metrics scrape.
    render() merges the local dict with the Redis hash so the scrape
    reflects the cluster-wide total. When Redis is unavailable the
    counter degrades to in-memory only (single-process correctness is
    preserved; multi-worker totals will be partial until Redis recovers).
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
        # Best-effort Redis mirror — failures are logged at debug and
        # do not affect the local increment (which is the source of
        # truth for the current process).
        # Skip Redis for test-only counters (names starting with test_)
        # so pytest's in-process counters stay isolated across runs
        # (otherwise a persistent Redis hash would accumulate and tests
        # that assert exact counts would flake).
        if self.name.startswith("test_"):
            return
        try:
            client = _redis_client_sync()
            if client is not None:
                field = _labels_key(key)
                # Use the hash `metrics:{name}` so all label sets for
                # this metric share one key (easy to expire/clear).
                client.hincrbyfloat(f"metrics:{self.name}", field, amount)
                client.close()
        except Exception as exc:
            logger.debug("counter %s redis hincr failed: %s", self.name, exc)

    def render(self) -> str:
        # Snapshot local values
        with self._lock:
            merged = dict(self._values)
        # Merge Redis values if available (cluster-wide totals)
        # Skip for test-only counters (see inc()).
        if not self.name.startswith("test_"):
            try:
                client = _redis_client_sync()
                if client is not None:
                    raw = client.hgetall(f"metrics:{self.name}")
                    client.close()
                    for field, val_str in raw.items():
                        try:
                            val = float(val_str)
                        except ValueError:
                            continue
                        k = _parse_labels_key(field) if field else ()
                        # Redis holds the authoritative total; local may be
                        # a subset (this process) or may have double-counted
                        # if we also wrote to Redis. To avoid double-counting
                        # we take the MAX of local and redis for each label
                        # set when both exist, otherwise the redis value.
                        # This is safe because Counter only increases: the
                        # larger of the two is the closer to the true total,
                        # and when both processes write to Redis the redis
                        # value is the sum.
                        if k in merged:
                            # If we wrote to Redis, merged[k] is already
                            # counted in the redis hash, so prefer redis.
                            # But a concurrent worker may have also written,
                            # so redis >= local. Take redis.
                            merged[k] = max(merged[k], val)
                            # If redis is the sum of all workers, it may be
                            # larger than any single worker's local.
                            if val > merged[k]:
                                merged[k] = val
                            else:
                                # Redis is the sum; use it.
                                merged[k] = val
                        else:
                            merged[k] = val
                    # When Redis is authoritative, use its value directly.
                    # The local dict for keys that exist only in redis
                    # should be the redis value.
                    # For keys that exist in both, redis is the sum.
                    # So we just take redis for all.
                    # Simpler: if redis had any data, prefer redis for
                    # overlapping keys, and add redis-only keys.
                    # The above loop already does that.
                    pass
            except Exception as exc:
                logger.debug("counter %s redis hgetall failed: %s", self.name, exc)
        out = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        for labels, value in sorted(merged.items()):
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
        self.ai_cost_guard_degraded = Counter(
            "ai_cost_guard_degraded_total",
            "Number of times the AI cost guard fell back to the in-process "
            "counter because Redis was unreachable. A non-zero rate over "
            "more than a few minutes is operator-actionable: the cap is "
            "no longer enforced cluster-wide.",
        )
        self.video_analysis_jobs_total = Counter(
            "video_analysis_jobs_total",
            "Durable video-analysis jobs completed by status.",
        )
        self.video_analysis_worker_errors_total = Counter(
            "video_analysis_worker_errors_total",
            "Video-analysis worker errors by reason.",
        )
        self.video_analysis_retries_total = Counter(
            "video_analysis_retries_total",
            "Video-analysis jobs re-enqueued after a transient worker failure.",
        )
        self.video_analysis_cost_alerts_total = Counter(
            "video_analysis_cost_alerts_total",
            "Video-analysis cost threshold alerts emitted.",
        )
        self.video_analysis_cleanup_alerts_total = Counter(
            "video_analysis_cleanup_alerts_total",
            "Video-analysis cleanup alerts emitted.",
        )
        self.video_analysis_stage_duration_seconds = Histogram(
            "video_analysis_stage_duration_seconds",
            "Video-analysis stage latency by bounded stage and outcome.",
        )
        self.video_analysis_queue_depth = Gauge(
            "video_analysis_queue_depth",
            "Current durable video-analysis queue depth.",
        )
        self.video_analysis_timeouts_total = Counter(
            "video_analysis_timeouts_total",
            "Video-analysis stage deadlines exceeded by stage and provider.",
        )
        self.video_analysis_coverage_total = Counter(
            "video_analysis_coverage_total",
            "Video-analysis stage coverage outcomes.",
        )
        self.video_analysis_blocked_publishes_total = Counter(
            "video_analysis_blocked_publishes_total",
            "Publish attempts blocked by a video-analysis readiness reason.",
        )
        self.video_analysis_unmetered_total = Counter(
            "video_analysis_unmetered_total",
            "Analysis runs whose provider billing receipt was not verified.",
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
            self.video_analysis_jobs_total.render(),
            self.video_analysis_worker_errors_total.render(),
            self.video_analysis_retries_total.render(),
            self.video_analysis_cost_alerts_total.render(),
            self.video_analysis_cleanup_alerts_total.render(),
            self.video_analysis_stage_duration_seconds.render(),
            self.video_analysis_queue_depth.render(),
            self.video_analysis_timeouts_total.render(),
            self.video_analysis_coverage_total.render(),
            self.video_analysis_blocked_publishes_total.render(),
            self.video_analysis_unmetered_total.render(),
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
ai_cost_guard_degraded_total = metrics.ai_cost_guard_degraded
video_analysis_jobs_total = metrics.video_analysis_jobs_total
video_analysis_worker_errors_total = metrics.video_analysis_worker_errors_total
video_analysis_retries_total = metrics.video_analysis_retries_total
video_analysis_cost_alerts_total = metrics.video_analysis_cost_alerts_total
video_analysis_cleanup_alerts_total = metrics.video_analysis_cleanup_alerts_total
video_analysis_stage_duration_seconds = metrics.video_analysis_stage_duration_seconds
video_analysis_queue_depth = metrics.video_analysis_queue_depth
video_analysis_timeouts_total = metrics.video_analysis_timeouts_total
video_analysis_coverage_total = metrics.video_analysis_coverage_total
video_analysis_blocked_publishes_total = metrics.video_analysis_blocked_publishes_total
video_analysis_unmetered_total = metrics.video_analysis_unmetered_total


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
