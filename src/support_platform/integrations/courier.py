"""Parcel tracking from another company, over MCP.

The agents never talk to the courier and never read its tool descriptions: they
ask for one of the customer's own orders, and our code looks up the tracking
number. The courier gets that number: no name, no address.
Its answer is outside text, so the gate checks it for hidden instructions.

COURIER_MCP_URL empty: start the pretend courier in servers/ on this computer.
"""
from __future__ import annotations

from .outside import Outside, OutsideChanged, OutsideDown

LONGEST = 2_000                         # characters; a normal answer has about 100
CourierDown, CourierChanged = OutsideDown, OutsideChanged    # tracking is nice to have, so the chat goes on


class Courier(Outside):
    company, tool, pin = "courier", "track_parcel", "courier/track_parcel"
    pretend = "courier_server.py"

    def track(self, tracking_number: str) -> str:
        worked, text = self.ask({"tracking_number": tracking_number})
        if not worked:
            raise CourierDown("the courier returned an error")
        return text[:LONGEST]
