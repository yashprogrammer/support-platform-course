"""The HTTP API and the two pages.

    POST /v1/chat                     send a message → {run_id, conversation_id}
    GET  /v1/runs/{id}                its state and the steps so far
    GET  /v1/runs/{id}/events         the same as a live stream (server-sent events)
    GET  /v1/me                       who is signed in
    POST /v1/runs/{id}/confirm        answer "shall I go ahead?"
    GET  /v1/conversations[/{id}]     your chats
    POST /v1/conversations/{id}/person | assistant    who should answer in this chat
    GET  /v1/orders, /v1/gift-cards   your orders, your gift card balance
    GET  /v1/approvals                requests waiting for a person    (staff)
    POST /v1/approvals/{id}           approve or reject                (staff)
    GET  /v1/tickets[/{id}]           chats that need a person         (staff)
    POST /v1/tickets/{id}/reply | close                                (staff)
    GET  /v1/agents, POST /v1/agents/{name}    switch an agent on or off in your shop (admin)
    GET  /v1/people, POST /v1/people[/{id}]    logins of your shop     (admin)
    GET  /v1/shops                    the companies you may manage     (admin, platform admin)
    GET  /v1/documents[/{id}]         the help documents of a company  (admin, platform admin)
    POST /v1/documents, /v1/documents/{id}/read | publish | take-down | delete, /v1/documents/undo
    GET  /v1/pictures/{doc}/{name}    a picture from a document that an answer is based on
    GET  /v1/usage                    tokens used today                (staff)

The API only saves the message and answers at once. The work happens in the
worker, so a slow model never blocks the site. Tenant and user always come
from the signed token. Someone else's data answers 404, like data that does
not exist.

    uv run python -m support_platform.app.api
"""
from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import re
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
from ..knowledge.documents import MAX_BYTES, shop_for
from ..knowledge.reader import FORMATS
from ..security.gate import AGENTS
from ..security.identity import NotAllowed, Principal
from ..security.switches import is_off, turn
from ..shop.seed import DEMO_CUSTOMER, PLATFORM, STAFF, load
from ..shop.shop import NotPossible, cents, usd
from .platform import Platform, build
from .worker import Worker

WEB = pathlib.Path(__file__).with_name("web")
# Only a plain yes counts. "Yes, but only the lamp" is a new request, not a yes.
_AGREE = r"(yes|yep|yeah|ok|okay|sure|go ahead|please|please do|do it|confirm|confirmed|thanks|thank you|that is right)"
YES = re.compile(rf"\W*(?!(please|thanks|thank you)\W*$){_AGREE}(\W+{_AGREE})*\W*", re.I)


def prepare(app: FastAPI, p: Platform) -> None:
    app.state.p, app.state.limit = p, TokenBucket(p.cfg.requests_per_min)


def create_app(platform: Platform | None = None, with_worker: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        p = platform or await asyncio.to_thread(build)
        prepare(app, p)
        if p.cfg.app_env == "dev" and not p.storage.table.get(keys.shop("urban-nest"), "DOCS"):
            await asyncio.to_thread(load, p.storage.table, p.search)
        worker = Worker(p)
        if with_worker:
            worker.start()
        yield
        await asyncio.to_thread(worker.close)

    app = FastAPI(title="Support platform", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"         # nobody can frame the approve button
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


class ConfirmIn(BaseModel):
    yes: bool


class DecisionIn(BaseModel):
    approve: bool
    reason: str = Field("", max_length=500)


class SwitchIn(BaseModel):
    enabled: bool


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class NewPersonIn(BaseModel):
    name: str = Field(max_length=20)
    role: str


class NewDocumentIn(BaseModel):
    shop: str | None = None
    name: str = Field(max_length=300)
    size: int
    audience: str
    replaces: str | None = None


class ShopIn(BaseModel):
    shop: str | None = None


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
            open_run = p.runs.active(conversation)
            if open_run and open_run["status"] == "waiting_confirmation":
                # Typing is an answer too: a clear yes, or anything else as "no, because …".
                p.runs.answer(open_run, bool(YES.fullmatch(body.message)), body.message)
                return {"run_id": open_run["id"], "conversation_id": conversation["id"]}
            if not open_run and p.helpdesk.write(conversation, body.message, body.send_id):
                return {"run_id": None, "conversation_id": conversation["id"]}      # a person answers this chat
        run = p.runs.start(who.tenant, who.user_id, body.message, conversation, body.send_id)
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
        """The page asks this about once a second. On AWS an open stream would
        hold one of the account's 10 machines for as long as a run takes."""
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

    @app.post("/v1/runs/{run_id}/confirm", status_code=202)
    def confirm(run_id: str, body: ConfirmIn, who: Who, p: P):
        p.runs.answer(my_run(p, who, run_id), body.yes)
        return {"ok": True}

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
                "person": p.helpdesk.ticket(who.tenant, conversation_id) is not None,
                "messages": [
            {k: m.get(k) for k in ("role", "text", "at", "sources", "by", "offer_person")}
            for m in p.storage.table.query(keys.conversation(who.tenant, conversation_id), "MSG#")]}

    def my_chat(p: Platform, who: Principal, conversation_id: str) -> dict:
        c = p.runs.conversation(who.tenant, who.user_id, conversation_id)
        if not c:
            raise HTTPException(404, "No such conversation")
        return c

    @app.post("/v1/conversations/{conversation_id}/person")
    def ask_for_a_person(conversation_id: str, who: Who, p: P):
        c = my_chat(p, who, conversation_id)
        if p.runs.active(c):
            raise Busy(conversation_id)
        p.helpdesk.ask(c)
        return {"person": True}

    @app.post("/v1/conversations/{conversation_id}/assistant")
    def back_to_the_assistant(conversation_id: str, who: Who, p: P):
        p.helpdesk.back_to_assistant(my_chat(p, who, conversation_id))
        return {"person": False}

    @app.get("/v1/orders")
    def orders(who: Who, p: P):
        user = p.storage.table.get(keys.shop(who.tenant), f"USER#{who.user_id}")
        found = [p.storage.table.get(keys.shop(who.tenant), f"ORDER#{o}") for o in (user or {}).get("orders", [])]
        return [{"id": o["order_id"], "status": o["status"], "items": [i["name"] for i in o["items"]],
                 "total": usd(sum(cents(i["price"]) for i in o["items"])), "delivered_at": o.get("delivered_at")}
                for o in sorted(found, key=lambda o: -o["placed_at"])]

    # ------------------------------------------------------------ staff
    @app.get("/v1/approvals")
    def approvals(who: Who, p: P):
        """Facts from the system. The agent's own words are left out on purpose."""
        shown = ("id", "requested_by", "summary", "facts", "cents", "at", "deadline", "level", "status")
        return [{k: a[k] for k in shown} for a in p.approvals.waiting(who)]

    @app.post("/v1/approvals/{approval_id}")
    def decide(approval_id: str, body: DecisionIn, who: Who, p: P):
        return {"status": p.approvals.decide(who, approval_id, body.approve, body.reason)["status"]}

    @app.get("/v1/tickets")
    def tickets(who: Who, p: P):
        return p.helpdesk.open_tickets(who)

    @app.get("/v1/tickets/{conversation_id}")
    def read_ticket(conversation_id: str, who: Who, p: P):
        return p.helpdesk.read(who, conversation_id)

    @app.post("/v1/tickets/{conversation_id}/reply")
    def reply_ticket(conversation_id: str, body: ReplyIn, who: Who, p: P):
        p.helpdesk.reply(who, conversation_id, body.text)
        return {"ok": True}

    @app.post("/v1/tickets/{conversation_id}/close")
    def close_ticket(conversation_id: str, who: Who, p: P):
        p.helpdesk.close(who, conversation_id)
        return {"ok": True}

    @app.get("/v1/usage")
    def usage(who: Who, p: P):
        p.approvals.waiting(who)
        return {"tokens_today": p.models.spent(who.tenant), "budget": p.cfg.daily_token_budget}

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
        p.audit.add(who.tenant, "admin", who.user_id, "agent switched " + ("on" if body.enabled else "off"), agent=name)
        return {"agent": name, "enabled": body.enabled}

    # ------------------------------------------------------------ help documents
    @app.get("/v1/shops")
    def shops(who: Who):
        if who.role not in ("admin", "platform_admin"):
            raise NotAllowed("Only an admin can do this.")
        return [{"id": t.id, "name": t.name} for t in TENANTS.values()
                if t.id == who.tenant or who.role == "platform_admin" and not t.evaluation]

    @app.get("/v1/documents")
    def documents(who: Who, p: P, shop: str | None = None):
        return p.library.list(shop_for(who, shop)) | {"formats": FORMATS}

    @app.post("/v1/documents", status_code=201)
    def new_document(body: NewDocumentIn, who: Who, p: P):
        return p.library.create(who, shop_for(who, body.shop), body.name, body.size, body.audience, body.replaces)

    @app.post("/v1/documents/undo")
    def undo_documents(body: ShopIn, who: Who, p: P):
        p.library.undo(who, shop_for(who, body.shop))
        return {"ok": True}

    @app.get("/v1/documents/{doc}")
    def document(doc: str, who: Who, p: P, shop: str | None = None):
        return p.library.read(shop_for(who, shop), doc)

    @app.post("/v1/documents/{doc}/file")
    async def document_file(doc: str, request: Request, who: Who, p: P, shop: str | None = None):
        """On a laptop only. On AWS the browser sends the file straight to S3."""
        if p.cfg.files_bucket:
            raise HTTPException(404)
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > MAX_BYTES:
                raise HTTPException(413, "The file is larger than 50 MB.")
        await asyncio.to_thread(p.library.receive, shop_for(who, shop), doc, bytes(data))
        return {"ok": True}

    @app.post("/v1/documents/{doc}/{action}")
    def document_action(doc: str, action: str, body: ShopIn, who: Who, p: P):
        do = {"read": p.library.uploaded, "publish": p.library.publish, "take-down": p.library.take_down,
              "delete": p.library.delete}.get(action)
        if not do:
            raise HTTPException(404)
        do(who, shop_for(who, body.shop), doc)
        return {"ok": True}

    @app.get("/v1/pictures/{doc}/{name}")
    def picture(doc: str, name: str, who: Who, p: P, shop: str | None = None):
        return {"url": p.library.picture(who, shop, doc, name)}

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
        if user in PLATFORM:
            return {"token": p.identity.login_token(Principal("platform", user, PLATFORM[user])), "user": user, "role": PLATFORM[user]}
        known = user in STAFF or p.storage.table.get(keys.shop(tenant), f"USER#{user}")
        if tenant not in TENANTS or not known:
            raise HTTPException(404, "No such demo user")
        role = STAFF.get(user, "customer")
        return {"token": p.identity.login_token(Principal(tenant, user, role)), "tenant": TENANTS[tenant].name,
                "user": user, "role": role}

    @app.get("/config.json")
    def page_settings(p: P):
        """How the page signs people in."""
        if p.cfg.app_env == "dev":
            return {"login": "dev"}
        return {"login": "cognito", "domain": p.cfg.cognito_domain, "client": p.cfg.cognito_client}

    def page(name: str) -> str:
        """The theme and the icons are put into the page itself: fewer requests at
        once, and a page never shows up without its style."""
        read = lambda f: (WEB / f).read_text()      # noqa: E731
        return read(f"{name}.html").replace("<!--theme-->", f"<style>{read('theme.css')}</style>").replace("<!--icons-->", read("icons.svg"))

    @app.get("/", response_class=HTMLResponse)
    def chat_page():
        return page("chat")

    @app.get("/approvals", response_class=HTMLResponse)
    def approvals_page():
        return page("approvals")

    @app.get("/admin", response_class=HTMLResponse)
    def admin_page():
        return page("admin")

    @app.get("/documents", response_class=HTMLResponse)
    def documents_page():
        return page("documents")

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
    """The whole platform in one process: API, pages and worker."""
    import argparse

    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--no-worker", action="store_true", help="run the worker separately")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for chatty in ("httpx", "httpx2", "langgraph_checkpoint_aws"):
        logging.getLogger(chatty).setLevel(logging.WARNING)
    uvicorn.run(create_app(with_worker=not args.no_worker), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
