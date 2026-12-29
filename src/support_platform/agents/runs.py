"""Crash-safe runs. One customer message = one run.

  start    save the run, the message and an outbox event together
  claim    a worker takes a lease and raises `epoch` by one
  renew    a background thread keeps the lease alive while the worker works
  finish   save the answer, but only if we still hold the lease
  recover  the worker looks for expired leases and queues those runs again

If a worker dies, its lease runs out, another worker claims the run and
LangGraph continues from the last saved step. If the first worker was only
slow, its old `epoch` no longer matches and the database refuses its writes.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager, suppress

from ..core import keys
from ..core.clock import now, stamp
from ..core.journal import event, message
from ..core.ports import Conflict, Put, Queue, Table
from .toolgate import LeaseLost

OPEN = ("queued", "running", "waiting_confirmation")


class Busy(Exception):
    """The last message in this conversation is still being answered."""


class Runs:
    def __init__(self, table: Table, queue: Queue, lease_seconds: float = 30, max_attempts: int = 3):
        self.table, self.queue, self.lease, self.max_attempts = table, queue, lease_seconds, max_attempts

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
               "status": "queued", "epoch": 0, "attempts": 0, "at": now()}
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
        run = {**run, "status": "queued", "attempts": 0,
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
        if run["attempts"] >= self.max_attempts:
            self._park(run)
            return None
        run |= {"status": "running", "epoch": run["epoch"] + 1, "attempts": run["attempts"] + 1,
                "gpk": "RUNS#leased", "gsk": stamp(now() + self.lease)}
        try:
            self.table.write(Put(run))
            return run
        except Conflict:
            return None

    def update(self, run: dict, *also: Put, **changes) -> dict:
        """Change the run, but only while we hold the lease."""
        for _ in range(8):
            fresh = self.get(run["tenant"], run["id"])
            if fresh["epoch"] != run["epoch"] or fresh["status"] != "running":
                raise LeaseLost(run["id"])
            fresh |= changes
            if fresh["status"] != "running":              # no lease needed any more
                fresh.pop("gpk", None), fresh.pop("gsk", None)
            try:
                self.table.write(Put(fresh), *also)
                return fresh
            except Conflict:
                continue
        raise LeaseLost(run["id"])

    @contextmanager
    def keep_lease(self, run: dict):
        """Renew in the background at a third of the lease time."""
        stop = threading.Event()

        def renew():
            while not stop.wait(self.lease / 3):
                try:
                    self.update(run, gsk=stamp(now() + self.lease))
                except LeaseLost:
                    return
        t = threading.Thread(target=renew, daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join()

    def retry_later(self, run: dict) -> None:
        """Our own error, not a crash: hand the run back at once."""
        self.update(run, status="queued")
        self._queue(run)

    # ------------------------------------------------------------ recovering
    def recover(self) -> int:
        """Find runs whose worker went silent and queue them again."""
        expired = self.table.due("RUNS#leased", stamp())
        for run in expired:
            run = {k: v for k, v in run.items() if k not in ("gpk", "gsk")}
            try:
                self.table.write(
                    Put({**run, "status": "queued"}),
                    event(run["tenant"], run["id"], "step", "Picking up where we left off"))
            except Conflict:
                continue                                  # it was renewed or finished
            self._queue(run)
        return len(expired)

    def _park(self, run: dict) -> None:
        """Too many failures: stop, tell the customer, call a person."""
        run |= {"status": "parked"}
        with suppress(Conflict):
            self.table.write(
                Put(run), event(run["tenant"], run["id"], "alarm", "Run parked after repeated failures"),
                message(run["tenant"], run["conversation_id"], "assistant",
                        "Something went wrong on our side. A person will take over from here."),
                ticket(run["tenant"], run["conversation_id"], run["user_id"], "run_failed"))


def ticket(tenant: str, conversation_id: str, user_id: str, reason: str) -> Put:
    """Work for a human agent. One open ticket per conversation."""
    return Put({"pk": keys.shop(tenant), "sk": f"TICKET#{conversation_id}", "at": now(),
                "conversation_id": conversation_id, "user_id": user_id, "reason": reason,
                "state": "open", "waiting": True}, force=True)
