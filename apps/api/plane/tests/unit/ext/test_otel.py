# Copyright (c) 2026-present HobOps and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""The fork's OpenTelemetry setup (plane/ext/otel.py): off by default, one role per process."""

import pytest

from plane.ext import otel


@pytest.mark.unit
@pytest.mark.parametrize(
    "argv, expected",
    [
        (["/usr/local/bin/gunicorn", "-w", "1", "plane.asgi:application"], "api"),
        (["/usr/local/bin/celery", "-A", "plane", "worker", "-l", "info"], "worker"),
        (["/usr/local/bin/celery", "-A", "plane", "beat", "-l", "info"], None),
        (["manage.py", "migrate"], None),
        (["/usr/local/bin/pytest"], None),
        ([], None),
    ],
)
def test_role(argv, expected):
    assert otel.role(argv) == expected


@pytest.mark.unit
def test_enabled_only_with_an_endpoint():
    assert not otel.enabled({})
    assert not otel.enabled({"OTEL_EXPORTER_OTLP_ENDPOINT": "  "})
    assert otel.enabled({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://alloy.alloy.svc.cluster.local:4318"})


@pytest.mark.unit
def test_setup_does_nothing_without_an_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.setattr(otel, "_configured", False)
    assert otel.setup("api") is False
    assert otel._configured is False


@pytest.mark.unit
def test_setup_installs_providers_and_instrumentations(monkeypatch):
    from opentelemetry import metrics, trace
    from opentelemetry.instrumentation.celery import CeleryInstrumentor
    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4318")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "http/protobuf")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "plane-test")
    monkeypatch.setattr(otel, "_configured", False)
    set_tracer, set_meter = [], []
    monkeypatch.setattr(trace, "set_tracer_provider", set_tracer.append)
    monkeypatch.setattr(metrics, "set_meter_provider", set_meter.append)
    try:
        assert otel.setup("worker") is True
        assert otel.setup("worker") is False  # idempotent
        assert set_tracer[0].resource.attributes["service.name"] == "plane-test-worker"
        assert set_meter, "no meter provider installed"
        assert PsycopgInstrumentor().is_instrumented_by_opentelemetry
        assert CeleryInstrumentor().is_instrumented_by_opentelemetry
    finally:
        PsycopgInstrumentor().uninstrument()
        CeleryInstrumentor().uninstrument()
        for provider in set_tracer + set_meter:
            provider.shutdown()
        monkeypatch.setattr(otel, "_configured", False)
