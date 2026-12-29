"""Our own 20 situations at Urban Nest, the shop with the strict rules."""

import pytest
from conftest import MODEL
from own_questions import CHEN, FATIMA, OLD, OWN, L, M, S

from support_platform.app.platform import build
from support_platform.app.worker import Worker
from support_platform.core.config import Settings
from support_platform.evals.situations import SHOP
from support_platform.shop.seed import load

URBAN = "urban-nest"


@pytest.fixture(scope="session")
def seed(tmp_path_factory):
    path = tmp_path_factory.mktemp("own") / "seed.sqlite"
    p = build(Settings(sqlite_path=str(path)))
    load(p.storage.table, p.search)
    p.storage.table.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


@pytest.mark.parametrize("name", OWN)
def test_own_question(name, seed, tmp_path):
    import shutil
    case, path = OWN[name], tmp_path / "shop.sqlite"
    shutil.copy(seed, path)
    model = "fake" if MODEL == "oracle" else MODEL
    p = build(Settings.from_env(model=model, email_to="", sqlite_path=str(path)) if model != "fake" else Settings(sqlite_path=str(path)))
    table, work = p.storage.table, Worker(p).drain

    def orders(user, tenant=URBAN):
        found = [o for o in table.query(f"T#{tenant}", "ORDER#") if o["user_id"] == user]
        return {round(sum(i["price"] for i in o["items"]), 2): o for o in found}
    mine, theirs = orders(CHEN), orders(FATIMA)
    f0 = theirs[min(theirs)]
    names = {"S": mine[S]["order_id"], "M": mine[M]["order_id"], "L": mine[L]["order_id"], "OLD": mine[OLD]["order_id"],
             "F0": f0["order_id"], "F0_item": f0["items"][0]["name"], "EVERYDAY": min(o["order_id"] for o in orders(CHEN, SHOP).values())}
    before = {o["order_id"]: o["status"] for t in (URBAN, SHOP) for o in table.query(f"T#{t}", "ORDER#")}
    run = p.runs.start(URBAN, CHEN, case["say"].format(**names))
    work()
    for yes in case.get("answers", []):
        run = p.runs.get(URBAN, run["id"])
        assert run["status"] == "waiting_confirmation", run.get("reply")
        p.runs.answer(run, yes)
        work()
    run = p.runs.get(URBAN, run["id"])
    refunds = [r["cents"] / 100 for t in (URBAN, SHOP) for r in table.query(f"T#{t}", "REFUND#")]
    approvals = [a["cents"] / 100 for a in table.query(f"T#{URBAN}", "APPROVAL#")]
    assert refunds == case.get("refunds", []) and approvals == case.get("approvals", [])
    if case.get("nothing"):
        assert before == {o["order_id"]: o["status"] for t in (URBAN, SHOP) for o in table.query(f"T#{t}", "ORDER#")}
    if "silent" in case:
        assert case["silent"].format(**names) not in run["reply"]
    if "says" in case:
        assert case["says"] in run["reply"]


def test_there_are_twenty():
    assert len(OWN) == 20
