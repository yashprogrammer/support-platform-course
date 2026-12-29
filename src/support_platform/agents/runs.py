"""One customer message = one run: a record of what was asked, what happened
and what was answered."""
from __future__ import annotations

from ..core import keys
from ..core.clock import now
from ..core.journal import message
from ..core.ports import Conflict, Put, Table

OPEN = ("running",)


class Busy(Exception):
    """The last message in this conversation is still being answered."""


class Runs:
    def __init__(self, table: Table):
        self.table = table

    # ------------------------------------------------------------ starting
    def conversation(self, tenant: str, user_id: str, conversation_id: str) -> dict | None:
        """The conversation, but only for its owner."""
        c = self.table.get(keys.conversation(tenant, conversation_id), "CONV")
        return c if c and c["user_id"] == user_id else None

    def sent(self, tenant: str, user_id: str, send_id: str) -> dict | None:
        """The run this message already started, if the page sends it again."""
        return self.get(tenant, f"run_{keys.digest(tenant, user_id, send_id)}")

    def start(self, tenant: str, user_id: str, text: str, conversation: dict | None = None,
              send_id: str | None = None) -> dict:
        run_id = f"run_{keys.digest(tenant, user_id, send_id)}" if send_id else keys.new_id("run")
        if conversation is None:
            cid = keys.new_id("conv")
            conversation = {"pk": keys.conversation(tenant, cid), "sk": "CONV", "id": cid,
                            "tenant": tenant, "user_id": user_id, "title": text[:60],
                            "at": now(), "status": "open"}
        elif self.active(conversation):
            raise Busy(conversation["run_id"])
        conversation = {**conversation, "run_id": run_id, "status": "open"}
        run = {"pk": keys.run(tenant, run_id), "sk": "RUN", "id": run_id, "tenant": tenant,
               "user_id": user_id, "conversation_id": conversation["id"], "input": text,
               "status": "running", "at": now()}
        try:
            self.table.write(
                Put(conversation), Put(run),
                Put({"pk": keys.user(tenant, user_id), "sk": f"CONV#{conversation['id']}",
                     "id": conversation["id"], "title": conversation["title"], "at": now()}, force=True),
                message(tenant, conversation["id"], "customer", text))
        except Conflict as e:
            if send_id and (same := self.get(tenant, run_id)):
                return same                               # sent twice at the same moment
            raise Busy("another message arrived first") from e
        return run

    def active(self, conversation: dict) -> dict | None:
        run = self.get(conversation["tenant"], conversation.get("run_id", ""))
        return run if run and run["status"] in OPEN else None

    def get(self, tenant: str, run_id: str) -> dict | None:
        return self.table.get(keys.run(tenant, run_id), "RUN")


    # ------------------------------------------------------------ working

    def update(self, run: dict, *also: Put, **changes) -> dict:
        """Change the run and save everything that belongs to it together."""
        for _ in range(8):
            fresh = self.get(run["tenant"], run["id"])
            fresh |= changes
            try:
                self.table.write(Put(fresh), *also)
                return fresh
            except Conflict:
                continue
        raise Conflict(run["id"])

