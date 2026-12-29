"""The parts that exist only on AWS, tried against moto (a pretend AWS)."""
from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from support_platform.core import tracing
from support_platform.security.identity import CognitoIdentity, NotAllowed, Principal

REGION = "ap-south-1"


@pytest.fixture
def cognito(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ident = CognitoIdentity("x" * 40, REGION, "pool-1", "client-1")
    monkeypatch.setattr(ident.keys, "get_signing_key_from_jwt", lambda t: type("K", (), {"key": key.public_key()}))

    def token(**changes):
        claims = {"iss": ident.issuer, "aud": "client-1", "exp": time.time() + 60, "token_use": "id",
                  "custom:tenant": "urban-nest", "custom:user_id": "chen", "custom:role": "customer"} | changes
        return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")
    return ident, token


def test_a_cognito_login_names_the_shop_and_the_role(cognito):
    ident, token = cognito
    assert ident.login(token()) == Principal("urban-nest", "chen", "customer")


@pytest.mark.parametrize("changes", [
    {"aud": "another-app"}, {"iss": "https://evil.example"}, {"exp": 1}, {"token_use": "access"},
    {"custom:tenant": None}, {"custom:role": "owner of everything"}])
def test_other_tokens_are_refused(cognito, changes):
    ident, token = cognito
    with pytest.raises(NotAllowed):
        ident.login(token(**changes))


def test_our_own_dev_login_does_not_work_with_cognito(cognito):
    ident, _ = cognito
    with pytest.raises(NotAllowed):
        ident.login(jwt.encode({"tenant": "urban-nest", "user_id": "x", "role": "admin"}, "x" * 40, algorithm="HS256"))


def test_traces_are_off_by_default_and_clean_when_on():
    assert tracing.traced({"id": "r"}) == {}
    assert "4111" not in str(tracing._clean([{"text": ("card 4111 1111 1111 1111",)}]))


def test_a_worker_that_stops_lets_its_open_question_finish():
    """Otherwise SQS gives the next message to a worker that is gone, and it stays hidden for minutes."""
    import threading
    import time

    from support_platform.app.worker import Worker
    w = Worker.__new__(Worker)
    w.stop, finished = threading.Event(), []
    w.threads = [threading.Thread(target=lambda: (time.sleep(0.3), finished.append("answered")), daemon=True)]
    w.threads[0].start()
    w.close()
    assert w.stop.is_set() and finished == ["answered"]


