# Copyright (c) 2026-present HobOps and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Traces must not carry OAuth codes or password reset tokens (fork, see FORK.md)."""

from unittest.mock import MagicMock

import pytest
from django.test import RequestFactory

from plane.ext.otel import _redact_auth_url


@pytest.mark.unit
@pytest.mark.parametrize("url", ["/auth/oidc/callback/?code=SECRET&state=SECRET", "/auth/reset-password/MQ/SECRET/"])
def test_auth_urls_are_redacted(url):
    span = MagicMock()
    _redact_auth_url(span, RequestFactory().get(url))
    recorded = {call.args[0]: call.args[1] for call in span.set_attribute.call_args_list}
    assert set(recorded) == {"http.url", "http.target"}
    assert "SECRET" not in str(recorded)


@pytest.mark.unit
def test_other_urls_are_untouched():
    span = MagicMock()
    _redact_auth_url(span, RequestFactory().get("/api/workspaces/?q=1"))
    span.set_attribute.assert_not_called()
