"""A stand-in for the customer's identity provider, for trying things out.

It gives a token to anybody who asks. Never run it where others can reach it.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

ISSUER = "https://identity.example.com"
AUDIENCE = "support-assistant"


class Provider:
    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def keys(self) -> dict[str, Any]:
        public = RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": "dev", "use": "sig", "alg": "RS256"}]}

    def token(self, groups: list[str], **changes: Any) -> str:
        claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "asha", "exp": int(time.time()) + 3600, "groups": groups}
        return jwt.encode(claims | changes, self._key, algorithm="RS256", headers={"kid": "dev"})


def serve(provider: Provider, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            address = urlsplit(self.path)
            if address.path == "/keys":
                body = json.dumps(provider.keys())
            elif address.path == "/token":
                body = provider.token(parse_qs(address.query).get("group", []))
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_: Any) -> None:
            pass

    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    serve(Provider(), "0.0.0.0", 9000).serve_forever()
