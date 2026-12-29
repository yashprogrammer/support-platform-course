"""The parts that exist only on AWS, tried against moto (a pretend AWS)."""
from __future__ import annotations

from support_platform.core import tracing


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


