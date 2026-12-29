# Copyright (c) 2026-present HobOps and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""OpenID Connect login (fork): initiation, callback, and the checks that guard the account."""

import uuid
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache.backends.locmem import LocMemCache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from plane.authentication.adapter.error import AUTHENTICATION_ERROR_CODES
from plane.authentication.provider.oauth import oidc
from plane.db.models import Account, User
from plane.license.models import Instance

ISSUER = "https://sso.example.com/application/o/plane/"
DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": "https://sso.example.com/application/o/authorize/",
    "token_endpoint": "https://sso.example.com/application/o/token/",
    "userinfo_endpoint": "https://sso.example.com/application/o/userinfo/",
}
USERINFO = {
    "sub": "abc123",
    "email": "Ana@Example.com",
    "email_verified": True,
    "given_name": "Ana",
    "family_name": "López",
}


def _response(payload, status=200):
    response = MagicMock()
    response.status_code = status
    response.ok = status < 400
    response.json.return_value = payload
    if status >= 400:
        import requests

        response.raise_for_status.side_effect = requests.HTTPError(status)
    return response


@pytest.fixture
def oidc_env(monkeypatch):
    monkeypatch.setenv("IS_OIDC_ENABLED", "1")
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_CLIENT_ID", "plane")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "not-a-secret")
    monkeypatch.setenv("ENABLE_SIGNUP", "1")
    with patch.object(oidc, "cache", LocMemCache(f"oidc-tests-{uuid.uuid4()}", {})):
        yield


@pytest.fixture
def instance(db):
    return Instance.objects.create(
        instance_name="Test Instance",
        instance_id=str(uuid.uuid4()),
        current_version="1.0.0",
        domain="http://localhost:8000",
        last_checked_at=timezone.now(),
        is_setup_done=True,
    )


def _http(discovery=DISCOVERY, userinfo=USERINFO, token=None):
    """Patch the provider's HTTP calls: discovery and userinfo (GET), token (POST)."""
    token = token if token is not None else {"access_token": "at", "id_token": "idt", "expires_in": 300}

    def get(url, *args, **kwargs):
        if url.endswith("/.well-known/openid-configuration"):
            return _response(discovery)
        if url == DISCOVERY["userinfo_endpoint"]:
            return _response(userinfo)
        raise AssertionError(f"unexpected GET {url}")

    post = MagicMock(return_value=_response(token))
    return (
        patch("plane.authentication.provider.oauth.oidc.requests.get", side_effect=get),
        patch("plane.authentication.adapter.oauth.requests.get", side_effect=get),
        patch("plane.authentication.adapter.oauth.requests.post", post),
        post,
    )


def _error_code(response):
    return parse_qs(urlparse(response.url).query).get("error_code", [None])[0]


def _initiate(client):
    get_patch, adapter_get, adapter_post, _ = _http()
    with get_patch, adapter_get, adapter_post:
        return client.get(reverse("oidc-initiate"), {"next_path": "/ws/projects"})


@pytest.mark.contract
@pytest.mark.django_db
class TestOIDCLogin:
    def test_initiate_redirects_with_state_and_pkce(self, oidc_env, instance):
        client = Client(HTTP_USER_AGENT="pytest")
        response = _initiate(client)

        assert response.status_code == 302
        url = urlparse(response.url)
        assert f"{url.scheme}://{url.netloc}{url.path}" == DISCOVERY["authorization_endpoint"]
        query = parse_qs(url.query)
        assert query["client_id"] == ["plane"]
        assert query["response_type"] == ["code"]
        assert query["code_challenge_method"] == ["S256"]
        assert "openid" in query["scope"][0].split()
        assert query["redirect_uri"][0].endswith("/auth/oidc/callback/")
        assert query["state"] == [client.session["state"]]
        assert client.session[oidc.PKCE_SESSION_KEY]

    def test_callback_creates_user_and_account(self, oidc_env, instance):
        client = Client(HTTP_USER_AGENT="pytest")
        _initiate(client)
        state = client.session["state"]
        verifier = client.session[oidc.PKCE_SESSION_KEY]

        get_patch, adapter_get, adapter_post, post = _http()
        with get_patch, adapter_get, adapter_post:
            response = client.get(reverse("oidc-callback"), {"code": "the-code", "state": state})

        assert response.status_code == 302
        assert _error_code(response) is None
        user = User.objects.get(email="ana@example.com")
        assert (user.first_name, user.last_name) == ("Ana", "López")
        account = Account.objects.get(user=user, provider="oidc")
        assert account.provider_account_id == "abc123"
        sent = post.call_args.kwargs["data"]
        assert sent["code"] == "the-code" and sent["code_verifier"] == verifier
        assert oidc.PKCE_SESSION_KEY not in client.session

    def _login(self, userinfo):
        client = Client(HTTP_USER_AGENT="pytest")
        _initiate(client)
        get_patch, adapter_get, adapter_post, _ = _http(userinfo=userinfo)
        with get_patch, adapter_get, adapter_post:
            response = client.get(reverse("oidc-callback"), {"code": "c", "state": client.session["state"]})
        return client, response

    def test_changed_email_keeps_the_linked_account(self, oidc_env, instance):
        self._login(USERINFO)
        ana = User.objects.get(email="ana@example.com")
        victim = User.objects.create(email="victim@example.com", username="victim")

        client, response = self._login({**USERINFO, "email": "victim@example.com"})

        assert _error_code(response) is None
        assert client.session["_auth_user_id"] == str(ana.id)
        assert not Account.objects.filter(user=victim).exists()

    def test_email_linked_to_another_identity_is_rejected(self, oidc_env, instance):
        self._login(USERINFO)

        client, response = self._login({**USERINFO, "sub": "someone-else"})

        assert _error_code(response) == str(AUTHENTICATION_ERROR_CODES["OIDC_OAUTH_PROVIDER_ERROR"])
        assert "_auth_user_id" not in client.session

    def test_unverified_email_is_rejected(self, oidc_env, instance):
        client = Client(HTTP_USER_AGENT="pytest")
        _initiate(client)
        state = client.session["state"]

        get_patch, adapter_get, adapter_post, _ = _http(userinfo={**USERINFO, "email_verified": False})
        with get_patch, adapter_get, adapter_post:
            response = client.get(reverse("oidc-callback"), {"code": "c", "state": state})

        assert _error_code(response) == str(AUTHENTICATION_ERROR_CODES["OAUTH_PROVIDER_UNVERIFIED_EMAIL"])
        assert not User.objects.filter(email="ana@example.com").exists()

    def test_unverified_email_allowed_when_check_is_off(self, oidc_env, instance, monkeypatch):
        monkeypatch.setenv("OIDC_REQUIRE_VERIFIED_EMAIL", "0")
        client = Client(HTTP_USER_AGENT="pytest")
        _initiate(client)
        state = client.session["state"]

        info = {k: v for k, v in USERINFO.items() if k != "email_verified"}
        get_patch, adapter_get, adapter_post, _ = _http(userinfo=info)
        with get_patch, adapter_get, adapter_post:
            response = client.get(reverse("oidc-callback"), {"code": "c", "state": state})

        assert _error_code(response) is None
        assert User.objects.filter(email="ana@example.com").exists()

    def test_callback_without_pkce_verifier_fails(self, oidc_env, instance):
        client = Client(HTTP_USER_AGENT="pytest")
        session = client.session
        session["state"] = "s1"
        session.save()

        get_patch, adapter_get, adapter_post, post = _http()
        with get_patch, adapter_get, adapter_post:
            response = client.get(reverse("oidc-callback"), {"code": "c", "state": "s1"})

        assert _error_code(response) == str(AUTHENTICATION_ERROR_CODES["OIDC_OAUTH_PROVIDER_ERROR"])
        post.assert_not_called()

    def test_state_mismatch_fails(self, oidc_env, instance):
        client = Client(HTTP_USER_AGENT="pytest")
        _initiate(client)

        response = client.get(reverse("oidc-callback"), {"code": "c", "state": "other"})

        assert _error_code(response) == str(AUTHENTICATION_ERROR_CODES["OIDC_OAUTH_PROVIDER_ERROR"])

    def test_discovery_for_another_issuer_is_rejected(self, oidc_env, instance):
        get_patch, adapter_get, adapter_post, _ = _http(discovery={**DISCOVERY, "issuer": "https://evil.example.com/"})
        with get_patch, adapter_get, adapter_post:
            response = Client(HTTP_USER_AGENT="pytest").get(reverse("oidc-initiate"))

        assert _error_code(response) == str(AUTHENTICATION_ERROR_CODES["OIDC_OAUTH_PROVIDER_ERROR"])

    def test_not_configured(self, oidc_env, instance, monkeypatch):
        monkeypatch.setenv("IS_OIDC_ENABLED", "0")

        response = Client(HTTP_USER_AGENT="pytest").get(reverse("oidc-initiate"))

        assert _error_code(response) == str(AUTHENTICATION_ERROR_CODES["OIDC_NOT_CONFIGURED"])

    def test_instance_reports_oidc(self, oidc_env, instance, monkeypatch):
        monkeypatch.setenv("OIDC_PROVIDER_NAME", "Authentik")

        config = Client(HTTP_USER_AGENT="pytest").get("/api/instances/").json()["config"]

        assert config["is_oidc_enabled"] is True
        assert config["oidc_provider_name"] == "Authentik"


@pytest.mark.unit
def test_is_verified_accepts_string_true():
    assert oidc.is_verified(True)
    assert oidc.is_verified("true")
    assert not oidc.is_verified("false")
    assert not oidc.is_verified(None)
