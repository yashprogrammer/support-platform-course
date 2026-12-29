"""The background process.

On AWS each loop below becomes its own Lambda function.

    uv run python -m support_platform.app.worker
"""
from __future__ import annotations

import logging
import signal
import threading
import time

from ..shop.payments import relay
from .platform import Platform, build

log = logging.getLogger(__name__)


class Worker:
    def __init__(self, p: Platform):
        self.p, self.stop = p, threading.Event()
        self.threads: list[threading.Thread] = []

    # One step of each job. Tests call these directly.
    def do_run(self, body: dict) -> None:
        self.p.engine.work(body["tenant"], body["run_id"])

    def do_payment(self, body: dict) -> None:
        self.p.payments.handle(body)

    def do_event(self, body: dict) -> None:
        if body["type"] == "approved":
            self.p.approvals.carry_out(self.p.gate, body["tenant"], body["id"])
        elif body["type"] == "email":
            self.p.mailer.deliver(body)

    def do_document(self, body: dict) -> None:
        self.p.library.work(body)

    def step(self, queue: str) -> bool:
        """Handle one message. An error leaves it in the queue, so it comes
        back; after five tries it lands in the dead-letter queue."""
        m = self.p.storage.queue.receive(queue)
        if m is None:
            return False
        handler = {"runs": self.do_run, "payments": self.do_payment, "events": self.do_event,
                   "documents": self.do_document}[queue]
        try:
            handler(m.body)
        except Exception:
            log.exception("%s message failed (try %s)", queue, m.receives)
            return True
        self.p.storage.queue.ack(m)
        return True

    def sweep(self) -> None:
        self.p.runs.recover()
        self.p.approvals.move_up_late_ones()

    def drain(self, limit: int = 200) -> None:
        """Tests: work until nothing is left to do."""
        for _ in range(limit):
            moved = relay(self.p.storage.table, self.p.storage.queue)
            if not any([self.step(q) for q in ("runs", "payments", "events", "documents")]) and not moved:
                return

    # ------------------------------------------------------------ the process
    def _loop(self, work, idle: float) -> None:
        while not self.stop.is_set():
            try:
                busy = work()
            except Exception:
                log.exception("worker loop error")
                busy = False
            if not busy:
                self.stop.wait(idle)

    def start(self, run_threads: int = 4) -> list[threading.Thread]:
        jobs = [(lambda: relay(self.p.storage.table, self.p.storage.queue), 0.1),
                (self.sweep, min(self.p.cfg.lease_seconds / 3, 5)),
                (lambda: self.step("payments"), 0.2), (lambda: self.step("events"), 0.2),
                (lambda: self.step("documents"), 0.5),
                *[(lambda: self.step("runs"), 0.1)] * run_threads]
        # Every question to SQS costs a little. Asking 38 times a second would be over a dollar a day,
        # so AWS answers when a message is there, or after five seconds.
        self.p.storage.queue.wait_seconds = 5
        threads = [threading.Thread(target=self._loop, args=j, daemon=True) for j in jobs]
        for t in threads:
            t.start()
        self.threads = threads
        return threads

    def close(self, seconds: float = 8) -> None:
        """Stop asking, and wait for the questions that are still open. Otherwise AWS
        may give a message to a worker that is gone, and it stays hidden for minutes."""
        self.stop.set()
        end = time.time() + seconds
        for t in self.threads:
            t.join(max(0, end - time.time()))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for chatty in ("httpx", "httpx2", "langgraph_checkpoint_aws"):
        logging.getLogger(chatty).setLevel(logging.WARNING)
    worker = Worker(build())
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: worker.stop.set())
    worker.start()
    log.info("worker ready")
    while not worker.stop.is_set():
        time.sleep(0.2)
    worker.close()


if __name__ == "__main__":
    main()
