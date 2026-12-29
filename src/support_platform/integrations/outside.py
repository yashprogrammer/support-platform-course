"""An MCP server that another company owns: the part every such client shares.

MCP is a standard way to use tools that another program offers. Rules for a
server we do not own:

  * only the address from the settings, never one from a chat or a model,
  * only the one tool we use, and only while it matches the fingerprint we
    approved (tool_pins.json),
  * it gets our own key for that company, never a customer's login token,
  * it has a few seconds. Then we go on without it.

Used by courier.py (parcel tracking) and mail.py (email).
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from contextlib import asynccontextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from ..core import keys
from ..core.config import ROOT
from .pins import FILE

log = logging.getLogger(__name__)


class OutsideDown(Exception):
    """No usable answer from the other company."""


class OutsideChanged(OutsideDown):
    """Their tool is not the one we approved."""


class Outside:
    company = tool = pin = ""
    pretend = ""                         # a stand-in in servers/, used when there is no address

    def __init__(self, url: str = "", key: str = "", seconds: float = 10):
        self.url, self.key, self.seconds = url, key, seconds

    def ask(self, args: dict) -> tuple[bool, str]:
        """Call the one tool. Returns (worked, their text)."""
        approved = json.loads(FILE.read_text()).get(self.pin)

        async def work(session: ClientSession):
            tool = await self._tool(session)
            if tool is None or self.fingerprint(tool) != approved:
                return None
            return await session.call_tool(self.tool, args)

        answer = self._run(work)
        if answer is None:
            raise OutsideChanged(f"the {self.company}'s tool changed since it was approved")
        text = "\n".join(c.text for c in answer.content if c.type == "text")
        return bool(text) and not answer.isError, text

    @staticmethod
    def fingerprint(t) -> str:
        return keys.digest(t.name, t.description, t.inputSchema)

    def current_fingerprint(self) -> str:
        """For `python -m support_platform.integrations.pins`, after a person has reviewed it."""
        return self.fingerprint(self._run(self._tool))

    async def _tool(self, session: ClientSession):
        return next((t for t in (await session.list_tools()).tools if t.name == self.tool), None)

    def _run(self, work):
        async def go():
            async with self._connect() as streams, ClientSession(*streams[:2]) as session:
                await session.initialize()
                return await work(session)
        try:
            return asyncio.run(asyncio.wait_for(go(), self.seconds))
        except Exception as e:  # noqa: BLE001 - whatever went wrong over there, we decide what happens here
            log.warning("%s not available: %r", self.company, e)
            raise OutsideDown(f"the {self.company} is not answering") from e

    @asynccontextmanager
    async def _connect(self):
        if self.url:
            headers = {"Authorization": f"Bearer {self.key}"} if self.key else None
            async with (create_mcp_http_client(headers=headers) as http,
                        streamable_http_client(self.url, http_client=http) as streams):
                yield streams
        else:                                 # a child process, without any of our keys
            server = [str(ROOT / "servers" / self.pretend)]
            async with stdio_client(StdioServerParameters(command=sys.executable, args=server)) as streams:
                yield streams
