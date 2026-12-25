import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import structlog
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from claims_triage.config import Settings

_trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)
_configured = False


def get_trace_id() -> str | None:
    return _trace_id_var.get()


@contextmanager
def bind_trace_id(trace_id: str) -> Iterator[None]:
    token = _trace_id_var.set(trace_id)
    try:
        yield
    finally:
        _trace_id_var.reset(token)


def _inject_trace_id(
    _logger: object,
    _method_name: str,
    event_dict: structlog.typing.EventDict,
) -> structlog.typing.EventDict:
    trace_id = _trace_id_var.get()
    if trace_id is not None:
        event_dict["trace_id"] = trace_id
    return event_dict


def configure_observability(settings: Settings) -> None:
    """Configure structured logging (structlog) and OpenTelemetry tracing."""
    global _configured
    if _configured:
        return

    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
    shared_processors: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        _inject_trace_id,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_json
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(level=log_level, format="%(message)s")

    resource = Resource.create({"service.name": settings.otel_service_name})
    provider = TracerProvider(resource=resource)
    if settings.otel_exporter_otlp_endpoint:
        exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _configured = True


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]


def get_tracer(name: str = "claims_triage") -> trace.Tracer:
    return trace.get_tracer(name)


def estimate_cost_usd(
    input_tokens: int | None,
    output_tokens: int | None,
    settings: Settings,
) -> float | None:
    if input_tokens is None and output_tokens is None:
        return None
    in_cost = ((input_tokens or 0) / 1_000_000.0) * settings.input_cost_per_1m_tokens
    out_cost = ((output_tokens or 0) / 1_000_000.0) * settings.output_cost_per_1m_tokens
    return round(in_cost + out_cost, 8)
