"""Who may sign in to a shop, managed by the shop's own admin.

Cognito keeps the logins and passwords. Our table keeps role and block for each
person the admin changed, and every request looks there. A login token lives for
an hour, so without that look a blocked person could carry on until it ends.

An admin sees and changes only their own shop, and never their own login, so
nobody locks the last admin out by accident.
"""
from __future__ import annotations

import re
import secrets
from typing import Protocol

from ..core import keys
from ..core.journal import Audit
from ..core.ports import Put, Table
from ..shop.seed import STAFF
from ..shop.shop import NotPossible
from .identity import NotAllowed, Principal

STAFF_ROLES = ("approver", "senior_approver", "admin")
DEMO_CUSTOMERS = {"chen": "chen_silva_7485", "fatima": "fatima_anderson_7445", "isabella": "isabella_brown_3584"}


class Directory(Protocol):
    """Where the logins live."""
    def list(self, tenant: str) -> list[dict]: ...
    def add(self, tenant: str, login: str, user_id: str, role: str, password: str) -> bool:
        """False if this directory has no passwords."""
    def set_role(self, login: str, role: str) -> None: ...
    def set_active(self, login: str, active: bool) -> None: ...


class DemoDirectory:
    """On a laptop there are no passwords: the page offers the demo people."""

    def list(self, tenant):
        people = {**{n: (u, "customer") for n, u in DEMO_CUSTOMERS.items()}, **{n: (n, r) for n, r in STAFF.items()}}
        return [{"login": f"{n}.{tenant}", "user_id": u, "role": r, "active": True} for n, (u, r) in people.items()]

    def add(self, tenant, login, user_id, role, password) -> bool:
        return False
    def set_role(self, login, role): ...
    def set_active(self, login, active): ...


class People:
    def __init__(self, table: Table, audit: Audit, directory: Directory | None = None):
        self.table, self.audit, self.directory = table, audit, directory or DemoDirectory()

    def check(self, who: Principal) -> Principal:
        """On every request: is this person still welcome, and with which role?"""
        p = self.table.get(keys.shop(who.tenant), f"PERSON#{who.user_id}")
        if not p:
            return who
        if not p["active"]:
            raise NotAllowed("This login is blocked.")
        return Principal(who.tenant, who.user_id, p["role"])

    # ------------------------------------------------------------ the admin
    def list(self, who: Principal) -> list[dict]:
        self._admin(who)
        changed = {p["user_id"]: {k: p[k] for k in ("login", "user_id", "role", "active")}
                   for p in self.table.query(keys.shop(who.tenant), "PERSON#")}
        found = {p["user_id"]: p for p in self.directory.list(who.tenant)} | changed
        return sorted(found.values(), key=lambda p: (p["role"] == "customer", p["login"]))

    def add(self, who: Principal, name: str, role: str) -> dict:
        """A new staff login. The password works once: Cognito asks for a new one."""
        name = name.strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9]{1,19}", name):
            raise NotPossible("Use 2 to 20 letters or digits for the name, starting with a letter.")
        self._staff_role(role)
        login = f"{name}.{who.tenant}"
        if any(name == p["user_id"] or login == p["login"] for p in self.list(who)):
            raise NotPossible(f"There is already a login {login}.")
        password = secrets.token_urlsafe(9) + "-Aa1"
        has_password = self.directory.add(who.tenant, login, name, role, password)
        self._save(who, {"login": login, "user_id": name, "role": role, "active": True}, "added a login")
        return {"login": login, "password": password if has_password else None}

    def set_role(self, who: Principal, user_id: str, role: str) -> None:
        p = self._other(who, user_id)
        self._staff_role(role)
        if p["role"] == "customer":
            raise NotPossible("A customer can't become staff. Add a new login instead.")
        self._save(who, {**p, "role": role}, "changed a role")
        self.directory.set_role(p["login"], role)

    def set_active(self, who: Principal, user_id: str, active: bool) -> None:
        p = self._other(who, user_id)
        self._save(who, {**p, "active": active}, "unblocked a login" if active else "blocked a login")
        self.directory.set_active(p["login"], active)       # ours first: it works at once

    # ------------------------------------------------------------ small helpers
    @staticmethod
    def _admin(who: Principal) -> None:
        if who.role != "admin":
            raise NotAllowed("Only an admin can do this.")

    @staticmethod
    def _staff_role(role: str) -> None:
        if role not in STAFF_ROLES:
            raise NotPossible("There is no such role.")

    def _other(self, who: Principal, user_id: str) -> dict:
        p = next((p for p in self.list(who) if p["user_id"] == user_id), None)
        if p is None:
            raise NotPossible("There is no such person in this shop.")
        if user_id == who.user_id:
            raise NotPossible("You can't change your own login.")
        return p

    def _save(self, who: Principal, p: dict, what: str) -> None:
        self.table.write(Put({"pk": keys.shop(who.tenant), "sk": f"PERSON#{p['user_id']}", **p}, force=True))
        self.audit.add(who.tenant, "admin", who.user_id, what, login=p["login"], role=p["role"])


def build_people(cfg, table: Table, audit: Audit) -> People:
    if cfg.cognito_pool:
        from ..adapters.aws import CognitoDirectory
        return People(table, audit, CognitoDirectory(cfg.cognito_pool, cfg.aws_region))
    return People(table, audit)
