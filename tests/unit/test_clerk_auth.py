"""Unit and API integration tests for Clerk JWT authentication."""

from __future__ import annotations

import base64
import json
import time
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from packages.adapters.auth.clerk import ClerkAuthAdapter
from packages.core.errors import AuthenticationError

_ISSUER = "https://clerk.example.test"
_JWKS_URL = "https://clerk.example.test/.well-known/jwks.json"


class _FakeJWKClient:
    """Minimal JWKClientProtocol implementation returning a preconfigured public key."""

    def __init__(self, public_key: rsa.RSAPublicKey) -> None:
        self._public_key = public_key

    def get_signing_key_from_jwt(self, token: str) -> Any:
        del token
        return SimpleNamespace(key=self._public_key)


def _generate_keypair() -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


def _sign_token(
    private_key: rsa.RSAPrivateKey,
    *,
    sub: str = "user_123",
    iss: str = _ISSUER,
    exp_offset: int = 300,
    extra: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": sub,
        "iss": iss,
        "iat": now,
        "exp": now + exp_offset,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "test-kid"})


def _unsigned_token(payload: dict[str, Any]) -> str:
    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "none", "typ": "JWT"}).encode("utf-8")
    ).rstrip(b"=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).rstrip(b"=")
    return f"{header.decode('ascii')}.{body.decode('ascii')}."


@pytest.fixture
def keypair() -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
    return _generate_keypair()


@pytest.fixture
def other_keypair() -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
    return _generate_keypair()


def _make_adapter(
    public_key: rsa.RSAPublicKey,
    *,
    audience: str | None = None,
    authorized_parties: list[str] | None = None,
    require_org: bool = False,
) -> ClerkAuthAdapter:
    return ClerkAuthAdapter(
        issuer=_ISSUER,
        jwks_url=_JWKS_URL,
        audience=audience,
        authorized_parties=authorized_parties,
        require_org=require_org,
        jwks_client=_FakeJWKClient(public_key),
    )


def test_verify_v1_jwt_claims(keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key)
    token = _sign_token(
        private_key,
        sub="user_v1",
        extra={
            "org_id": "org_v1_xyz",
            "org_role": "org:member",
            "email": "alice@example.test",
        },
    )

    principal = adapter.verify_bearer_token(token)

    assert principal.user_id == "user_v1"
    assert principal.workspace_id == "org_v1_xyz"
    assert principal.org_role == "org:member"
    assert principal.email == "alice@example.test"


def test_verify_v2_jwt_claims(keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key)
    token = _sign_token(
        private_key,
        sub="user_v2",
        extra={"o": {"id": "org_v2_abc", "rol": "org:admin"}},
    )

    principal = adapter.verify_bearer_token(token)

    assert principal.user_id == "user_v2"
    assert principal.workspace_id == "org_v2_abc"
    assert principal.org_role == "org:admin"


def test_verify_solo_user_derives_deterministic_workspace(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key, require_org=False)
    token = _sign_token(private_key, sub="user_solo_42")

    first = adapter.verify_bearer_token(token)
    second = adapter.verify_bearer_token(token)

    assert first.workspace_id.startswith("ws_")
    assert first.workspace_id == second.workspace_id


def test_verify_missing_org_rejected_when_required(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key, require_org=True)
    token = _sign_token(private_key, sub="user_no_org")

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_verify_rejects_expired_token(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key)
    token = _sign_token(private_key, exp_offset=-60)

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_verify_rejects_wrong_issuer(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key)
    token = _sign_token(private_key, iss="https://evil.example.test")

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_verify_rejects_wrong_signing_key(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
    other_keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    _, public_key = keypair
    wrong_private_key, _ = other_keypair
    adapter = _make_adapter(public_key)
    token = _sign_token(wrong_private_key)

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_verify_rejects_wrong_audience(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key, audience="comixlab-api")
    token = _sign_token(private_key, extra={"aud": "other-api"})

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_verify_rejects_disallowed_azp(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    adapter = _make_adapter(public_key, authorized_parties=["https://app.comixlab.test"])
    token = _sign_token(private_key, extra={"azp": "https://untrusted.example.test"})

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_verify_rejects_unsigned_alg_none_token(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    _, public_key = keypair
    adapter = _make_adapter(public_key)
    now = int(time.time())
    token = _unsigned_token(
        {"sub": "user_fake", "iss": _ISSUER, "iat": now, "exp": now + 300}
    )

    with pytest.raises(AuthenticationError):
        adapter.verify_bearer_token(token)


def test_api_clerk_auth_and_workspace_isolation(
    keypair: tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey],
) -> None:
    private_key, public_key = keypair
    settings = Settings(
        env="test",
        auth_provider="clerk",
        auth_clerk_issuer=_ISSUER,
        auth_clerk_jwks_url=_JWKS_URL,
    )
    app = create_app(container=build_container(settings))
    app.state.container.auth = _make_adapter(public_key)
    client = TestClient(app)

    project_payload = {
        "title": "Clerk Protected Project",
        "rights_attested": True,
        "rights_attestation_version": "v1",
    }

    missing = client.post("/v1/projects", json=project_payload)
    assert missing.status_code == 401
    assert missing.headers.get("www-authenticate") == "Bearer"

    alpha_token = _sign_token(
        private_key, sub="user_alpha", extra={"org_id": "org_alpha", "org_role": "org:admin"}
    )
    created = client.post(
        "/v1/projects",
        json=project_payload,
        headers={
            "Authorization": f"Bearer {alpha_token}",
            "X-Workspace-Id": "org_victim",
        },
    )
    assert created.status_code == 201
    project_body = created.json()
    assert project_body["workspace_id"] == "org_alpha"
    project_id = project_body["id"]

    beta_token = _sign_token(
        private_key, sub="user_beta", extra={"org_id": "org_beta", "org_role": "org:admin"}
    )
    cross_tenant = client.post(
        f"/v1/projects/{project_id}/uploads/init",
        json={
            "filename": "clip.mp4",
            "content_type": "video/mp4",
            "size_bytes": 1024,
        },
        headers={"Authorization": f"Bearer {beta_token}"},
    )
    assert cross_tenant.status_code == 404


def test_build_container_forbids_dev_header_in_prod() -> None:
    settings = Settings(env="prod", auth_provider="dev_header")

    with pytest.raises(ValueError, match="dev_header"):
        build_container(settings=settings)


def test_build_container_requires_https_clerk_issuer() -> None:
    settings = Settings(
        env="test",
        auth_provider="clerk",
        auth_clerk_issuer="http://clerk.example.test",
        auth_clerk_jwks_url=_JWKS_URL,
    )

    with pytest.raises(ValueError, match="HTTPS"):
        build_container(settings=settings)
