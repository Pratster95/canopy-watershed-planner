"""OpenTelemetry distributed tracing setup for local and optional GCP backends."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)

_CONFIGURED = False


def configure_tracing(
    *,
    service_name: str = "canopy-watershed-planner",
    exporter_mode: str = "none",
    otlp_endpoint: str = "",
    project_id: str | None = None,
    custom_exporter: SpanExporter | None = None,
    force: bool = False,
) -> TracerProvider:
    """Configure an OpenTelemetry TracerProvider linking spans end to end.

    Args:
        service_name: Logical service name attached to every span resource.
        exporter_mode: One of ``"none"``, ``"console"``, ``"otlp"``, or ``"cloud_trace"``.
        otlp_endpoint: OTLP HTTP collector URL when ``exporter_mode == "otlp"``.
        project_id: Optional personal/sandbox GCP project for Cloud Trace export.
        custom_exporter: Optional exporter (e.g., ``InMemorySpanExporter`` in tests).
        force: Replace an existing configured provider (useful in test suites).
    """
    global _CONFIGURED
    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        if custom_exporter is not None:
            current.add_span_processor(SimpleSpanProcessor(custom_exporter))
            _CONFIGURED = True
            return current
        if _CONFIGURED and not force:
            return current

    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "agents-for-good",
            "deployment.data_classification": "synthetic",
        }
    )
    provider = TracerProvider(resource=resource)

    if custom_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(custom_exporter))
    elif exporter_mode == "console":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif exporter_mode == "otlp" and otlp_endpoint:
        try:  # pragma: no cover - optional dependency
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-not-found]
                OTLPSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))
        except ImportError:
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif exporter_mode == "cloud_trace" and project_id:
        try:  # pragma: no cover - optional GCP dependency
            from opentelemetry.exporter.cloud_trace import (  # type: ignore[import-not-found]
                CloudTraceSpanExporter,
            )

            provider.add_span_processor(
                BatchSpanProcessor(CloudTraceSpanExporter(project_id=project_id))
            )
        except ImportError:
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    _CONFIGURED = True
    return provider


def get_tracer(name: str = "canopy_watershed_planner") -> trace.Tracer:
    """Return an OpenTelemetry tracer bound to the active provider."""
    return trace.get_tracer(name)


def get_current_trace_context() -> dict[str, str | None]:
    """Return the active W3C hex trace_id and span_id for log correlation."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx is None or not ctx.is_valid:
        return {"trace_id": None, "span_id": None}
    return {
        "trace_id": format(ctx.trace_id, "032x"),
        "span_id": format(ctx.span_id, "016x"),
    }
