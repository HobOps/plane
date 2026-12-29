# Copyright (c) 2026-present HobOps and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Generic OpenID Connect login (fork, see FORK.md).

One identity provider per instance, configured by its issuer URL: the endpoints come from
``<issuer>/.well-known/openid-configuration``. Authorization code flow with PKCE (S256) and
a confidential client. The user comes from the userinfo endpoint, called with the access
token obtained over TLS straight from the token endpoint, so the id_token is stored but not
needed for identity (OpenID Connect Core 3.1.3.7 allows TLS validation in place of the
signature check in this case).

The account is keyed on ``sub``: once linked, a changed email at the provider does not move
the login to another Plane account. The email only links the first login. It must be marked verified by the provider unless
``OIDC_REQUIRE_VERIFIED_EMAIL`` is "0": an unverified email could otherwise take over the
Plane account that already uses it.
"""

import base64
import hashlib
import os
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlparse

import pytz
import requests
from django.core.cache import cache

from plane.authentication.adapter.error import (
    AUTHENTICATION_ERROR_CODES,
    AuthenticationException,
)
from plane.authentication.adapter.oauth import OauthAdapter
from plane.db.models import Account
from plane.license.utils.instance_value import get_configuration_value

DISCOVERY_CACHE_SECONDS = 3600
HTTP_TIMEOUT = 10
DEFAULT_SCOPES = "openid email profile"
PKCE_SESSION_KEY = "oidc_code_verifier"


def _error(name):
    return AuthenticationException(error_code=AUTHENTICATION_ERROR_CODES[name], error_message=name)


def oidc_settings():
    """The instance's OIDC settings, from the database or the environment."""
    keys = [
        ("IS_OIDC_ENABLED", "0"),
        ("OIDC_ISSUER", ""),
        ("OIDC_CLIENT_ID", ""),
        ("OIDC_CLIENT_SECRET", ""),
        ("OIDC_SCOPES", DEFAULT_SCOPES),
        ("OIDC_REQUIRE_VERIFIED_EMAIL", "1"),
    ]
    values = get_configuration_value([{"key": k, "default": os.environ.get(k, d)} for k, d in keys])
    return {k: (v or "").strip() for (k, _), v in zip(keys, values)}


def discover(issuer):
    """The provider's discovery document, cached. Raises OIDC_PROVIDER_ERROR when unusable."""
    issuer = issuer.rstrip("/")
    cache_key = "oidc:discovery:" + hashlib.sha256(issuer.encode()).hexdigest()
    document = cache.get(cache_key)
    if document:
        return document
    try:
        response = requests.get(f"{issuer}/.well-known/openid-configuration", timeout=HTTP_TIMEOUT)
        response.raise_for_status()
        document = response.json()
    except (requests.RequestException, ValueError):
        raise _error("OIDC_OAUTH_PROVIDER_ERROR")
    # The document must describe this issuer (OpenID Connect Discovery 4.3).
    if not isinstance(document, dict) or str(document.get("issuer", "")).rstrip("/") != issuer:
        raise _error("OIDC_OAUTH_PROVIDER_ERROR")
    for key in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
        if not _is_http_url(document.get(key)):
            raise _error("OIDC_OAUTH_PROVIDER_ERROR")
    cache.set(cache_key, document, DISCOVERY_CACHE_SECONDS)
    return document


def _is_http_url(value):
    parsed = urlparse(value or "")
    return parsed.scheme in ("https", "http") and bool(parsed.netloc)


def pkce_pair():
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def is_verified(value):
    # Some providers send the claim as a string.
    return value is True or (isinstance(value, str) and value.lower() == "true")


class OIDCOAuthProvider(OauthAdapter):
    provider = "oidc"

    def __init__(self, request, code=None, state=None, callback=None):
        settings = oidc_settings()
        if not (
            settings["IS_OIDC_ENABLED"] == "1"
            and settings["OIDC_CLIENT_ID"]
            and settings["OIDC_CLIENT_SECRET"]
            and _is_http_url(settings["OIDC_ISSUER"])
        ):
            raise _error("OIDC_NOT_CONFIGURED")

        self.require_verified_email = settings["OIDC_REQUIRE_VERIFIED_EMAIL"] != "0"
        scope = settings["OIDC_SCOPES"] or DEFAULT_SCOPES
        if "openid" not in scope.split():
            scope = f"openid {scope}"

        document = discover(settings["OIDC_ISSUER"])
        redirect_uri = f"{'https' if request.is_secure() else 'http'}://{request.get_host()}/auth/oidc/callback/"

        auth_url = None
        if state:
            # Initiation: a fresh PKCE verifier for this login, kept in the session.
            verifier, challenge = pkce_pair()
            request.session[PKCE_SESSION_KEY] = verifier
            params = {
                "client_id": settings["OIDC_CLIENT_ID"],
                "scope": scope,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
            separator = "&" if "?" in document["authorization_endpoint"] else "?"
            auth_url = f"{document['authorization_endpoint']}{separator}{urlencode(params)}"

        super().__init__(
            request,
            self.provider,
            settings["OIDC_CLIENT_ID"],
            scope,
            redirect_uri,
            auth_url,
            document["token_endpoint"],
            document["userinfo_endpoint"],
            settings["OIDC_CLIENT_SECRET"],
            code,
            callback=callback,
        )

    def authentication_error_code(self):
        return "OIDC_OAUTH_PROVIDER_ERROR"

    def set_token_data(self):
        verifier = self.request.session.pop(PKCE_SESSION_KEY, None)
        if not verifier:
            raise _error("OIDC_OAUTH_PROVIDER_ERROR")
        data = {
            "code": self.code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }
        token_response = self.get_user_token(data=data, headers={"Accept": "application/json"})
        if not token_response.get("access_token"):
            raise _error("OIDC_OAUTH_PROVIDER_ERROR")
        expires_in = token_response.get("expires_in")
        super().set_token_data(
            {
                "access_token": token_response.get("access_token"),
                "refresh_token": token_response.get("refresh_token", None),
                "access_token_expired_at": (
                    datetime.now(tz=pytz.utc) + timedelta(seconds=int(expires_in)) if expires_in else None
                ),
                "refresh_token_expired_at": None,
                "id_token": token_response.get("id_token", ""),
            }
        )

    def set_user_data(self):
        info = self.get_user_response()
        sub = str(info.get("sub") or "").strip()
        email = str(info.get("email") or "").strip().lower()
        if not sub or not email:
            raise _error("OIDC_OAUTH_PROVIDER_ERROR")
        if self.require_verified_email and not is_verified(info.get("email_verified")):
            raise _error("OAUTH_PROVIDER_UNVERIFIED_EMAIL")

        # The sub is the identity; the email only links a Plane account on the first login.
        linked = Account.objects.filter(provider=self.provider, provider_account_id=sub).select_related("user").first()
        if linked:
            email = linked.user.email
        elif Account.objects.filter(provider=self.provider, user__email=email).exists():
            # The Plane account with this email already belongs to another identity.
            raise _error("OIDC_OAUTH_PROVIDER_ERROR")

        first_name = info.get("given_name") or ""
        last_name = info.get("family_name") or ""
        if not first_name:
            first_name = info.get("name") or info.get("preferred_username") or ""
            last_name = ""

        super().set_user_data(
            {
                "email": email,
                "user": {
                    "provider_id": sub,
                    "email": email,
                    "avatar": info.get("picture") or "",
                    "first_name": first_name,
                    "last_name": last_name,
                    "is_password_autoset": True,
                },
            }
        )
