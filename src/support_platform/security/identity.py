"""Who is asking, and which agent is acting for them.

Two signed tokens (JWT):
  * a login token: tenant, user, role. Later, on AWS, Cognito signs it.
  * a handoff: the same facts plus the agent and the run. Every tool call must
    carry one, so an agent cannot claim another tenant, user or agent name.

Nothing here is ever read from the chat text.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import jwt

ROLES = ("customer", "approver", "senior_approver", "admin", "platform_admin")


class NotAllowed(Exception):
    """Missing, expired, faked or wrong identity."""


@dataclass(frozen=True)
class Principal:
    tenant: str
    user_id: str
    role: str = "customer"


@dataclass(frozen=True)
class Handoff:
    """`agent` works for `user_id` in run `run_id`, attempt `epoch`."""
    tenant: str
    user_id: str
    agent: str
    run_id: str
    conversation_id: str
    epoch: int


class Identity:
    def __init__(self, secret: str):
        self.secret = secret

    def _sign(self, kind: str, claims: dict, seconds: int) -> str:
        import time
        return jwt.encode({**claims, "aud": kind, "exp": int(time.time()) + seconds},
                          self.secret, algorithm="HS256")

    def _open(self, kind: str, token: str) -> dict:
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"], audience=kind,
                                options={"require": ["exp", "aud"]})
        except jwt.PyJWTError as e:
            raise NotAllowed(str(e)) from e
        return {k: v for k, v in claims.items() if k not in ("aud", "exp")}

    def login_token(self, who: Principal, seconds: int = 8 * 3600) -> str:
        return self._sign("login", asdict(who), seconds)

    def login(self, token: str) -> Principal:
        return self._known(Principal(**self._open("login", token)))

    @staticmethod
    def _known(who: Principal) -> Principal:
        if who.role not in ROLES:
            raise NotAllowed("unknown role")
        return who

    def sign_handoff(self, h: Handoff) -> str:
        return self._sign("handoff", asdict(h), 3600)

    def open_handoff(self, token: str) -> Handoff:
        return Handoff(**self._open("handoff", token))


def build_identity(cfg) -> Identity:
    return Identity(cfg.jwt_secret)
