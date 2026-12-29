"""Checks who is asking, with a token from the customer's identity provider."""

from dataclasses import dataclass

import jwt

from assistant.settings import SignInSettings


@dataclass(frozen=True)
class Person:
    id: str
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
        try:
            key = self._keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256", "ES256"],
                audience=self._settings.oidc_audience,
                issuer=self._settings.oidc_issuer,
                options={"require": ["exp", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as error:
            raise ProviderDown from error
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as error:
            raise NotSignedIn from error
        groups = claims.get(self._settings.oidc_groups_claim, [])
        if not isinstance(groups, list):
            groups = [groups]
        return Person(claims["sub"], frozenset(group for group in groups if isinstance(group, str)))
