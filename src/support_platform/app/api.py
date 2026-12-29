"""The HTTP API and the two pages.

    POST /v1/chat                     send a message → {run_id, conversation_id}
    GET  /v1/runs/{id}                its state and the steps so far
    GET  /v1/runs/{id}/events         the same as a live stream (server-sent events)
    GET  /v1/me                       who is signed in
    GET  /v1/conversations[/{id}]     your chats
    GET  /v1/orders, /v1/gift-cards   your orders, your gift card balance
    GET  /v1/agents, POST /v1/agents/{name}    switch an agent on or off in your shop (admin)
    GET  /v1/people, POST /v1/people[/{id}]    logins of your shop     (admin)

The agents run inside the request, so POST /v1/chat answers when they are done.
Tenant and user always come
from the signed token. Someone else's data answers 404, like data that does
not exist.

    uv run python -m support_platform.app.api
"""
from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from ..agents.runs import Busy
from ..core import keys
from ..core.ratelimit import TokenBucket
from ..core.tenants import TENANTS
from ..security.gate import AGENTS
from ..security.identity import NotAllowed, Principal
from ..security.switches import is_off, turn
from ..shop.seed import DEMO_CUSTOMER, STAFF, load
from ..shop.shop import NotPossible, cents, usd
from .platform import Platform, build

WEB = pathlib.Path(__file__).with_name("web")


def prepare(app: FastAPI, p: Platform) -> None:
    app.state.p, app.state.limit = p, TokenBucket(p.cfg.requests_per_min)


def create_app(platform: Platform | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        p = platform or await asyncio.to_thread(build)
        prepare(app, p)
        if p.cfg.app_env == "dev" and not p.storage.table.get(keys.shop("urban-nest"), "DOCS"):
            await asyncio.to_thread(load, p.storage.table, p.search)
        yield

    app = FastAPI(title="Support platform", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        return response

    @app.exception_handler(NotAllowed)
    async def not_allowed(_, e: NotAllowed):
        return JSONResponse({"detail": str(e)}, 403)

    @app.exception_handler(NotPossible)
    async def not_possible(_, e: NotPossible):
        return JSONResponse({"detail": str(e)}, 409)

    @app.exception_handler(Busy)
    async def busy(_, e: Busy):
        return JSONResponse({"detail": "Please wait: your last message is still being answered."}, 409)

    routes(app)
    return app


def platform_of(request: Request) -> Platform:
    return request.app.state.p


P = Annotated[Platform, Depends(platform_of)]


def signed_in(request: Request, p: P, authorization: Annotated[str, Header()] = "") -> Principal:
    try:
        who = p.identity.login(authorization.removeprefix("Bearer ").strip())
    except NotAllowed as e:
        raise HTTPException(401, "Please sign in.") from e
    who = p.people.check(who)
    if not request.app.state.limit.allow(f"{who.tenant}/{who.user_id}"):
        raise HTTPException(429, "Too many requests. Please slow down.")
    return who


Who = Annotated[Principal, Depends(signed_in)]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    send_id: str | None = Field(None, min_length=8, max_length=64)     # the page's own number for this message


class SwitchIn(BaseModel):
    enabled: bool


class NewPersonIn(BaseModel):
    name: str = Field(max_length=20)
    role: str


class PersonIn(BaseModel):
    role: str | None = None
    active: bool | None = None


def routes(app: FastAPI) -> None:
    # ------------------------------------------------------------ chat
    @app.post("/v1/chat", status_code=202)
    def chat(body: ChatIn, who: Who, p: P):
        conversation = None
        if who.role != "customer":
            raise NotAllowed("You are signed in as staff. This chat is for customers.")
        if body.send_id and (sent := p.runs.sent(who.tenant, who.user_id, body.send_id)):
            return {"run_id": sent["id"], "conversation_id": sent["conversation_id"]}      # sent twice, answered once
        if body.conversation_id:
            conversation = p.runs.conversation(who.tenant, who.user_id, body.conversation_id)
            if not conversation:
                raise HTTPException(404, "No such conversation")
        run = p.runs.start(who.tenant, who.user_id, body.message, conversation, body.send_id)
        p.engine.work(who.tenant, run["id"])               # the customer waits here
        return {"run_id": run["id"], "conversation_id": run["conversation_id"]}

    def my_run(p: Platform, who: Principal, run_id: str) -> dict:
        run = p.runs.get(who.tenant, run_id)
        if not run or run["user_id"] != who.user_id:
            raise HTTPException(404, "No such run")
        return run

    def view(run: dict) -> dict:
        return {k: run.get(k) for k in ("id", "status", "reply", "outcome", "conversation_id", "question")}

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str, who: Who, p: P):
        run = my_run(p, who, run_id)
        steps = [e["text"] for e in p.storage.table.query(keys.run(who.tenant, run_id), "EV#")
                 if e["kind"] in ("step", "approval", "handoff")]
        return view(run) | {"steps": steps}

    @app.get("/v1/runs/{run_id}/events")
    async def follow(run_id: str, who: Who, p: P):
        """Progress as it happens, then the final state. The reply itself is
        sent only after the answer check, never word by word."""
        my_run(p, who, run_id)

        async def stream():
            last, idle = "", 0
            while idle < 600:                               # about two minutes of silence
                new = [e for e in await asyncio.to_thread(p.storage.table.query, keys.run(who.tenant, run_id), "EV#")
                       if e["sk"] > last]
                run = await asyncio.to_thread(p.runs.get, who.tenant, run_id)
                for e in new:
                    last, idle = e["sk"], 0
                    if e["kind"] in ("step", "approval", "handoff"):
                        yield f"event: step\ndata: {json.dumps(e['text'])}\n\n"
                if run["status"] not in ("queued", "running"):
                    yield f"event: end\ndata: {json.dumps(view(run))}\n\n"
                    return
                idle += 1
                await asyncio.sleep(0.2)
        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/v1/me")
    def me(who: Who):
        return {"user": who.user_id, "role": who.role, "shop": TENANTS[who.tenant].name if who.tenant in TENANTS else "All companies"}

    @app.get("/v1/gift-cards")
    def gift_cards(who: Who, p: P):
        user = p.storage.table.get(keys.shop(who.tenant), f"USER#{who.user_id}") or {"payment_methods": {}}
        return [{"balance": usd(cents(m["balance"]))} for m in user["payment_methods"].values() if m["source"] == "gift_card"]

    @app.get("/v1/conversations")
    def conversations(who: Who, p: P):
        found = p.storage.table.query(keys.user(who.tenant, who.user_id), "CONV#")
        return sorted(({"id": c["id"], "title": c["title"], "at": c["at"]} for c in found), key=lambda c: -c["at"])

    @app.get("/v1/conversations/{conversation_id}")
    def conversation(conversation_id: str, who: Who, p: P):
        c = my_chat(p, who, conversation_id)
        run = p.runs.active(c)
        return {"id": c["id"], "title": c["title"], "run": view(run) if run else None,
                "messages": [
            {k: m.get(k) for k in ("role", "text", "at", "sources", "by", "offer_person")}
            for m in p.storage.table.query(keys.conversation(who.tenant, conversation_id), "MSG#")]}

    def my_chat(p: Platform, who: Principal, conversation_id: str) -> dict:
        c = p.runs.conversation(who.tenant, who.user_id, conversation_id)
        if not c:
            raise HTTPException(404, "No such conversation")
        return c

    @app.get("/v1/orders")
    def orders(who: Who, p: P):
        user = p.storage.table.get(keys.shop(who.tenant), f"USER#{who.user_id}")
        found = [p.storage.table.get(keys.shop(who.tenant), f"ORDER#{o}") for o in (user or {}).get("orders", [])]
        return [{"id": o["order_id"], "status": o["status"], "items": [i["name"] for i in o["items"]],
                 "total": usd(sum(cents(i["price"]) for i in o["items"])), "delivered_at": o.get("delivered_at")}
                for o in sorted(found, key=lambda o: -o["placed_at"])]

    # ------------------------------------------------------------ admin
    @app.get("/v1/people")
    def people(who: Who, p: P):
        return p.people.list(who)

    @app.post("/v1/people", status_code=201)
    def add_person(body: NewPersonIn, who: Who, p: P):
        return p.people.add(who, body.name, body.role)

    @app.post("/v1/people/{user_id}")
    def change_person(user_id: str, body: PersonIn, who: Who, p: P):
        if body.role is not None:
            p.people.set_role(who, user_id, body.role)
        if body.active is not None:
            p.people.set_active(who, user_id, body.active)
        return {"ok": True}

    @app.get("/v1/agents")
    def agents(who: Who, p: P):
        if who.role != "admin":
            raise NotAllowed("Only an admin can do this.")
        return [{"agent": a, "enabled": not is_off(p.storage.table, who.tenant, a)} for a in AGENTS]

    @app.post("/v1/agents/{name}")
    def switch(name: str, body: SwitchIn, who: Who, p: P):
        """The off switch, for the admin's own shop only. It works at the
        agent's next step."""
        if who.role != "admin":
            raise NotAllowed("Only an admin can do this.")
        if name not in AGENTS:
            raise HTTPException(404, "No such agent")
        turn(p.storage.table, who.tenant, name, on=body.enabled)
        return {"agent": name, "enabled": body.enabled}

    # ------------------------------------------------------------ health and pages
    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/readyz")
    def readyz(p: P):
        try:
            p.storage.table.get("HEALTH", "x")
        except Exception as e:
            raise HTTPException(503, "The database is not answering") from e
        return {"ok": True}

    @app.get("/dev/login")
    def dev_login(p: P, tenant: str = "urban-nest", user: str = DEMO_CUSTOMER):
        """Local only: sign in as anyone without a password. Cognito does this on AWS."""
        if p.cfg.app_env != "dev":
            raise HTTPException(404)
        known = user in STAFF or p.storage.table.get(keys.shop(tenant), f"USER#{user}")
        if tenant not in TENANTS or not known:
            raise HTTPException(404, "No such demo user")
        role = STAFF.get(user, "customer")
        return {"token": p.identity.login_token(Principal(tenant, user, role)), "tenant": TENANTS[tenant].name,
                "user": user, "role": role}

    @app.get("/config.json")
    def page_settings(p: P):
        """How the page signs people in."""
        return {"login": "dev"}

    def page(name: str) -> str:
        """The theme and the icons are put into the page itself: fewer requests at
        once, and a page never shows up without its style."""
        read = lambda f: (WEB / f).read_text()      # noqa: E731
        return read(f"{name}.html").replace("<!--theme-->", f"<style>{read('theme.css')}</style>").replace("<!--icons-->", read("icons.svg"))

    @app.get("/", response_class=HTMLResponse)
    def chat_page():
        return page("chat")

    @app.get("/admin", response_class=HTMLResponse)
    def admin_page():
        return page("admin")

    @app.get("/signin.js")
    def signin_script():
        return Response((WEB / "signin.js").read_text(), media_type="text/javascript")

    @app.get("/reply.js")
    def reply_script():
        return Response((WEB / "reply.js").read_text(), media_type="text/javascript")

    @app.get("/logo.svg")
    def logo():
        return Response((WEB / "logo.svg").read_text(), media_type="image/svg+xml", headers={"cache-control": "max-age=86400"})

    @app.get("/font.woff2")
    def font():
        return Response((WEB / "font.woff2").read_bytes(), media_type="font/woff2", headers={"cache-control": "max-age=31536000"})


app = create_app()


def main() -> None:
    """The whole platform in one process: API and pages."""
    import argparse

    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8100)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for chatty in ("httpx", "httpx2"):
        logging.getLogger(chatty).setLevel(logging.WARNING)
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
