"""Checks who is asking, with a token from the customer's identity provider."""

import base64
import hashlib
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx2
import jwt

from assistant.settings import SignInSettings


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    groups: frozenset[str]


class NotSignedIn(Exception):
    pass


class ProviderDown(Exception):
    pass


class SignIn:
    def __init__(self, settings: SignInSettings) -> None:
        self._settings = settings
        self._keys = jwt.PyJWKClient(settings.oidc_keys_url, timeout=5)

    def person(self, token: str) -> Person:
        """From the token that a program sends with each request."""
        return self._person(self._claims(token, self._settings.oidc_audience))

    def browser_address(self, back_to: str, state: str, nonce: str, verifier: str) -> str:
        """Where to send a person to sign in."""
        digest = hashlib.sha256(verifier.encode()).digest()
        query = {
            "response_type": "code",
            "client_id": self._settings.oidc_client_id,
            "redirect_uri": back_to,
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        return f"{self._settings.oidc_authorize_url}?{urlencode(query)}"

    def person_from_code(self, code: str, back_to: str, nonce: str, verifier: str) -> Person:
        """When the person comes back from the identity provider."""
        try:
            response = httpx2.post(
                self._settings.oidc_token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": back_to,
                    "client_id": self._settings.oidc_client_id,
                    "client_secret": self._settings.oidc_client_secret.get_secret_value(),
                    "code_verifier": verifier,
                },
                timeout=10,
            )
        except httpx2.HTTPError as error:
            raise ProviderDown from error
        if response.status_code >= 500:
            raise ProviderDown
        if not response.is_success:
            raise NotSignedIn
        claims = self._claims(response.json().get("id_token", ""), self._settings.oidc_client_id)
        if claims.get("nonce") != nonce:
            raise NotSignedIn
        return self._person(claims)

    def _claims(self, token: str, audience: str) -> dict[str, Any]:
        try:
            key = self._keys.get_signing_key_from_jwt(token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=["RS256", "ES256"],
                audience=audience,
                issuer=self._settings.oidc_issuer,
                options={"require": ["exp", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            raise ProviderDown from error
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as error:
            raise NotSignedIn from error
        return claims

    def _person(self, claims: dict[str, Any]) -> Person:
        groups = claims.get(self._settings.oidc_groups_claim, [])
        if not isinstance(groups, list):
            groups = [groups]
        name = claims.get("email") or claims.get("name") or claims["sub"]
        return Person(claims["sub"], str(name), frozenset(group for group in groups if isinstance(group, str)))
