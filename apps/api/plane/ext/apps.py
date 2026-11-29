# Copyright (c) 2026-present Maciej Szymczak and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.apps import AppConfig


class ExtConfig(AppConfig):
    name = "plane.ext"
    verbose_name = "Hangar Extensions"

    def ready(self):
        # OpenTelemetry traces and metrics, off unless OTEL_EXPORTER_OTLP_ENDPOINT is set.
        from plane.ext.otel import setup_for_process

        setup_for_process()
