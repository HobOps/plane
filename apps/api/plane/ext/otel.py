# Copyright (c) 2026-present HobOps and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""OpenTelemetry traces and metrics for the API and the Celery workers (fork, see FORK.md).

Off unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. Everything else uses the standard
OpenTelemetry environment variables (``OTEL_EXPORTER_OTLP_PROTOCOL``,
``OTEL_RESOURCE_ATTRIBUTES``, ``OTEL_TRACES_SAMPLER``, ``OTEL_PYTHON_DJANGO_EXCLUDED_URLS``...).

- API (gunicorn + uvicorn workers): a span and the ``http.server.duration`` histogram per
  request (Django), and a span per database query (psycopg).
- Celery workers: a span per task, and the database spans inside it.

``service.name`` is ``OTEL_SERVICE_NAME`` (default ``plane``) plus the role: ``plane-api``,
``plane-worker``. Other processes (beat, migrations, manage.py) export nothing.

This is not upstream's instance telemetry (``plane.license.bgtasks.telemetry_metrics``,
``OTLP_ENDPOINT``), which reports counts to telemetry.plane.so when the instance allows it.
It builds its own providers and is not affected by the global ones set here.
"""

import logging
import os
import sys

logger = logging.getLogger(__name__)

_configured = False


def role(argv=None):
    """Which Plane process this is: "api", "worker" or None (nothing to export)."""
    argv = sys.argv if argv is None else argv
    if not argv:
        return None
    prog = os.path.basename(argv[0])
    if "gunicorn" in prog or "uvicorn" in prog:
        return "api"
    if "celery" in prog and "worker" in argv[1:]:
        return "worker"
    return None


def enabled(environ=None):
    environ = os.environ if environ is None else environ
    return bool(environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip())


def setup(process_role):
    """Install the tracer and meter providers and the instrumentations. Idempotent."""
    global _configured
    if _configured or not process_role or not enabled():
        return False

    from opentelemetry import metrics, trace
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if os.environ.get("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc").strip().lower().startswith("http"):
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    else:
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

    base = os.environ.get("OTEL_SERVICE_NAME", "").strip() or "plane"
    # Resource.create() also reads OTEL_RESOURCE_ATTRIBUTES; service.name set here wins.
    resource = Resource.create({SERVICE_NAME: f"{base}-{process_role}"})

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))

    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

    PsycopgInstrumentor().instrument(skip_dep_check=True)

    if process_role == "api":
        from opentelemetry.instrumentation.django import DjangoInstrumentor

        DjangoInstrumentor().instrument(request_hook=_redact_auth_url)
    elif process_role == "worker":
        from opentelemetry.instrumentation.celery import CeleryInstrumentor

        CeleryInstrumentor().instrument()

    _configured = True
    logger.info("OpenTelemetry export on for %s-%s", base, process_role)
    return True


def _redact_auth_url(span, request):
    """Keep OAuth codes and password reset tokens, which travel in /auth/ URLs, out of the traces."""
    if not span or not span.is_recording() or not request.path.startswith("/auth/"):
        return
    path = "/".join(request.path.split("/")[:3]) + "/..."
    span.set_attribute("http.target", path)
    span.set_attribute("http.url", f"{request.scheme}://redacted{path}")


def setup_for_process():
    """Called from ExtConfig.ready(), in every process that loads Django.

    The API has no --preload, so ready() runs inside each gunicorn worker and the exporter
    threads live there. Celery's prefork pool forks after ready(), and threads do not survive
    a fork: the worker is set up in each child, on worker_process_init.
    """
    process_role = role()
    if not process_role or not enabled():
        return
    try:
        if process_role == "worker":
            from celery.signals import worker_process_init

            worker_process_init.connect(lambda **_: _safe_setup("worker"), weak=False)
        else:
            _safe_setup(process_role)
    except Exception:  # telemetry must never stop Plane from starting
        logger.exception("OpenTelemetry setup failed; continuing without it")


def _safe_setup(process_role):
    try:
        setup(process_role)
    except Exception:
        logger.exception("OpenTelemetry setup failed; continuing without it")
