from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import HttpUrl, SecretStr

from assistant.api import create_app
from assistant.settings import ReviewSettings, Settings, SignInSettings
from dev.standins import AUDIENCE, CLIENT_ID, CLIENT_SECRET, ISSUER

MODEL = Path(__file__).parent.parent / "model"
SECRET = "webhook-secret-for-the-tests-0000"
PUBLIC_URL = "http://testserver"


def client(database_url: str, standins: str) -> TestClient:
    sign_in = SignInSettings(
        oidc_issuer=ISSUER,
        oidc_audience=AUDIENCE,
        oidc_keys_url=f"{standins}/keys",
        oidc_client_id=CLIENT_ID,
        oidc_client_secret=SecretStr(CLIENT_SECRET),
        oidc_authorize_url=f"{standins}/authorize",
        oidc_token_url=f"{standins}/oauth/token",
    )
    review = ReviewSettings(
        public_url=HttpUrl(PUBLIC_URL),
        session_key=SecretStr("session-key-for-the-tests-0000000"),
        approver_group="support",
        webhook_secret=SecretStr(SECRET),
    )
    app = create_app(Settings(database_url=database_url, model_dir=MODEL), sign_in, review)
    return TestClient(app, raise_server_exceptions=False, follow_redirects=False)
