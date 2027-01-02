from pathlib import Path
from typing import Literal

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["claude", "ollama", "groq"]
Effort = Literal["low", "medium", "high"]


class Settings(BaseSettings):
    """Read from environment variables of the same name."""

    database_url: str
    model_dir: Path = Path("model")


class SignInSettings(BaseSettings):
    # The customer's identity provider, such as Okta, Entra ID or Keycloak.
    oidc_issuer: str
    # The audience of tokens for the search API.
    oidc_audience: str
    # Where its public keys are. Not discovered, so that a wrong issuer cannot
    # point us somewhere else.
    oidc_keys_url: str
    # The claim that lists a person's groups.
    oidc_groups_claim: str = "groups"

    # For people who sign in to the review page in a browser.
    oidc_client_id: str
    oidc_client_secret: SecretStr
    oidc_authorize_url: str
    oidc_token_url: str


class ReviewSettings(BaseSettings):
    public_url: HttpUrl  # where people open the review page
    session_key: SecretStr = Field(min_length=32)
    approver_group: str  # who may see tickets and approve drafts
    webhook_secret: SecretStr = Field(min_length=32)


class WorkerSettings(BaseSettings):
    freshdesk_url: HttpUrl  # such as https://example.freshdesk.com
    freshdesk_api_key: SecretStr


class ModelSettings(BaseSettings):
    model_config = SettingsConfigDict(env_ignore_empty=True)

    ai_provider: Provider = "claude"
    anthropic_api_key: SecretStr | None = None  # only for Claude
    groq_api_key: SecretStr | None = None  # only for Groq
    # Without these, the provider's usual model and address.
    ai_model: str | None = None
    ai_base_url: str | None = None
    # How long the model thinks. By default medium for Claude and low for Groq.
    ai_effort: Effort | None = None
    # Writes the draft when the first model fails. It gets the same tickets, so the customer must agree to it too.
    ai_backup_provider: Provider | None = None
    ai_backup_model: str | None = None
    ai_backup_base_url: str | None = None
    # Words that look like names but must not be hidden, such as the product. With commas between.
    words_to_keep: str = ""
