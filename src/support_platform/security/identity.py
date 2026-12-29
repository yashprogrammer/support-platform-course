"""Who is asking, and which agent is acting for them.

Two signed tokens (JWT):
  * a login token: tenant, user, role. Locally we sign it; on AWS, Cognito does.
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


class CognitoIdentity(Identity):
    """On AWS, Cognito signs the login token. API Gateway checks it first and
    we check it again here. Shop and role are set by the shop's admin in
    Cognito; the customer cannot change them. Handoffs stay ours."""

    def __init__(self, secret: str, region: str, pool: str, client: str):
        super().__init__(secret)
        self.issuer, self.client = f"https://cognito-idp.{region}.amazonaws.com/{pool}", client
        self.keys = jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json")

    def login(self, token: str) -> Principal:
        try:
            c = jwt.decode(token, self.keys.get_signing_key_from_jwt(token).key, algorithms=["RS256"],
                           audience=self.client, issuer=self.issuer, options={"require": ["exp", "aud", "iss"]})
            if c.get("token_use") != "id":
                raise NotAllowed("not a login token")
            return self._known(Principal(c["custom:tenant"], c["custom:user_id"], c["custom:role"]))
        except (jwt.PyJWTError, KeyError) as e:
            raise NotAllowed(str(e)) from e


def build_identity(cfg) -> Identity:
    if cfg.cognito_pool:
        return CognitoIdentity(cfg.jwt_secret, cfg.aws_region, cfg.cognito_pool, cfg.cognito_client)
    return Identity(cfg.jwt_secret)
