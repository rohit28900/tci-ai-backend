"""Content-free application metrics and optional Langfuse model observations."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import perf_counter, time

from prometheus_client import Counter, Histogram

logger = logging.getLogger("tci.telemetry")
correlation_id: ContextVar[str | None] = ContextVar("telemetry_request_id", default=None)
HTTP_DURATION = Histogram("tci_http_request_duration_seconds", "API request latency", ("route", "method", "status"),
                          buckets=(.005, .01, .025, .05, .1, .25, .5, 1, 2, 5, 10, 20, 45, 60))
MODEL_DURATION = Histogram("tci_model_call_duration_seconds", "Model request latency", ("operation", "outcome"),
                           buckets=(.05, .1, .25, .5, 1, 2, 5, 10, 20, 30, 45, 60))
MODEL_TOKENS = Counter("tci_model_tokens", "Provider-reported tokens", ("operation", "direction"))
TOKEN_BUCKET_SECONDS = 300
TOKEN_BUCKET_COUNT = 12
_token_buckets: dict[int, dict[str, int]] = {}
_token_bucket_lock = Lock()
INGESTION_DURATION = Histogram("tci_ingestion_attempt_duration_seconds", "Ingestion job attempt latency",
                               ("stage", "status"), buckets=(.1, .25, .5, 1, 2, 5, 10, 30, 60, 120, 300))
_client = None


def configure_tracing(settings):
    global _client
    if not settings.langfuse_base_url or not settings.langfuse_public_key or not settings.langfuse_secret_key:
        return
    try:
        from langfuse import Langfuse

        _client = Langfuse(
            base_url=str(settings.langfuse_base_url).rstrip("/"),
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            environment=settings.app_env,
        )
    except Exception:
        logger.warning("langfuse_initialization_failed")


def shutdown_tracing():
    global _client
    if _client is not None:
        try:
            _client.shutdown()
        except Exception:
            logger.warning("langfuse_shutdown_failed")
        finally:
            _client = None


def record_token_bucket(operation: str, usage: dict[str, int]) -> None:
    tokens = usage.get("total")
    if tokens is None and "input" in usage:
        if "output" in usage or operation == "embedding":
            tokens = usage["input"] + usage.get("output", 0)
    if tokens is None:
        return
    bucket = int(time()) // TOKEN_BUCKET_SECONDS
    with _token_bucket_lock:
        for expired in [key for key in _token_buckets if key <= bucket - TOKEN_BUCKET_COUNT]:
            del _token_buckets[expired]
        counts = _token_buckets.setdefault(bucket, {})
        counts[operation] = counts.get(operation, 0) + tokens


def token_usage_history() -> list[dict]:
    bucket = int(time()) // TOKEN_BUCKET_SECONDS
    with _token_bucket_lock:
        return [
            {
                "start_unix_seconds": key * TOKEN_BUCKET_SECONDS,
                "chat": _token_buckets.get(key, {}).get("chat"),
                "embedding": _token_buckets.get(key, {}).get("embedding"),
            }
            for key in range(bucket - TOKEN_BUCKET_COUNT + 1, bucket + 1)
        ]


@contextmanager
def model_call(operation: str, model: str | None):
    started = perf_counter()
    observation = None
    usage = {}
    outcome = "error"
    try:
        if _client is not None:
            try:
                metadata = {"request_id": correlation_id.get()} if correlation_id.get() else {}
                observation = _client.start_observation(
                    name=operation, as_type="embedding" if operation == "embedding" else "generation",
                    model=model, metadata=metadata,
                )
            except Exception:
                logger.warning("langfuse_observation_start_failed")
        yield usage
        outcome = "success"
    finally:
        MODEL_DURATION.labels(operation, outcome).observe(perf_counter() - started)
        for direction, count in usage.items():
            MODEL_TOKENS.labels(operation, direction).inc(count)
        record_token_bucket(operation, usage)
        if observation is not None:
            try:
                observation.update(usage_details=usage or None, level="DEFAULT" if outcome == "success" else "ERROR")
                observation.end()
            except Exception:
                logger.warning("langfuse_observation_end_failed")


def record_usage(target: dict, response: dict):
    usage = response.get("usage")
    if isinstance(usage, dict):
        for source, direction in (("prompt_tokens", "input"), ("completion_tokens", "output"), ("total_tokens", "total")):
            count = usage.get(source)
            if type(count) is int and count >= 0:
                target[direction] = count
