"""One customer message = one run.

  start    save the run and the message, then put the run in the queue
  claim    a worker takes the run
  update   save its progress and, at the end, the answer

A run that a killed worker had taken stays "running" for ever. Nobody notices.
"""
from __future__ import annotations

from ..core import keys
from ..core.clock import now
from ..core.journal import message
from ..core.ports import Conflict, Put, Queue, Table

OPEN = ("queued", "running", "waiting_confirmation")


class Busy(Exception):
    """The last message in this conversation is still being answered."""


class Runs:
    def __init__(self, table: Table, queue: Queue):
        self.table, self.queue = table, queue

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
               "status": "queued", "at": now()}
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
        self._queue(run)
        return run

    def active(self, conversation: dict) -> dict | None:
        run = self.get(conversation["tenant"], conversation.get("run_id", ""))
        return run if run and run["status"] in OPEN else None

    def get(self, tenant: str, run_id: str) -> dict | None:
        return self.table.get(keys.run(tenant, run_id), "RUN")

    def _queue(self, run: dict) -> None:
        self.queue.send("runs", {"tenant": run["tenant"], "run_id": run["id"]})

    def answer(self, run: dict, yes: bool, text: str = "") -> None:
        """The customer replied to "shall I go ahead?". Continue the run."""
        if run["status"] != "waiting_confirmation":
            raise Busy("Nothing is waiting for an answer.")
        run = {**run, "status": "queued",
               "answer": {"yes": yes, "text": text, "plan": run["question"]["plan"],
                          "interrupt": run["question"]["interrupt"]}}
        try:
            self.table.write(Put(run), message(
                run["tenant"], run["conversation_id"], "customer", text or ("Yes" if yes else "No")))
        except Conflict as e:
            raise Busy("Already answered.") from e
        self._queue(run)

    # ------------------------------------------------------------ working
    def claim(self, tenant: str, run_id: str) -> dict | None:
        """Take the run, or None if it is not ours to take."""
        run = self.get(tenant, run_id)
        if not run or run["status"] != "queued":
            return None
        run |= {"status": "running"}
        try:
            self.table.write(Put(run))
            return run
        except Conflict:
            return None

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


def ticket(tenant: str, conversation_id: str, user_id: str, reason: str) -> Put:
    """Work for a human agent. One open ticket per conversation."""
    return Put({"pk": keys.shop(tenant), "sk": f"TICKET#{conversation_id}", "at": now(),
                "conversation_id": conversation_id, "user_id": user_id, "reason": reason,
                "state": "open", "waiting": True}, force=True)
