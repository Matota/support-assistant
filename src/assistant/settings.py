from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Read from environment variables of the same name."""

    database_url: str
    model_dir: Path = Path("model")


class SignInSettings(BaseSettings):
    # The customer's identity provider, such as Okta, Entra ID or Keycloak.
    oidc_issuer: str
    oidc_audience: str
    # Where its public keys are. Not discovered, so that a wrong issuer cannot
    # point us somewhere else.
    oidc_keys_url: str
    # The claim that lists a person's groups.
    oidc_groups_claim: str = "groups"
