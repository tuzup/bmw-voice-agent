"""MCP server exposing the mock backends as tools (Streamable HTTP, own container).

Every customer-data tool takes a session_id. The app adds it from the live call; the
model never sees or sets it, and never passes order numbers or VINs for lookups.
The handover tools at the bottom are used by the app and the agent console only.
"""

import os

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from .store import Backend

backend = Backend()
# log_level WARNING also hides uvicorn's access line for every MCP request.
mcp = MCPServer("bmw-mock-backends", instructions="Mock BMW customer-care backends (fictional data).",
                log_level="WARNING")


@mcp.tool()
def verify_customer(session_id: str, first_name: str, surname: str, order_no: str | None = None,
                    vin_last6: str | None = None) -> dict:
    """Verify the caller: name plus exactly one of order_no or vin_last6. Max 2 failed attempts."""
    return backend.verify_customer(session_id, first_name, surname, order_no, vin_last6)


@mcp.tool()
def get_delivery_status(session_id: str) -> dict:
    """Delivery status of the verified caller's order (order system)."""
    return backend.get_delivery_status(session_id)


@mcp.tool()
def get_charging_history(session_id: str) -> dict:
    """Recent charging sessions of the verified caller's car. Historical data, not a diagnosis."""
    return backend.get_charging_history(session_id)


@mcp.tool()
def get_connected_services_status(session_id: str) -> dict:
    """My BMW app connection status and known connected-services outages."""
    return backend.get_connected_services_status(session_id)


@mcp.tool()
def get_warranty_info(session_id: str) -> dict:
    """Warranty coverage and claims of the verified caller's car."""
    return backend.get_warranty_info(session_id)


@mcp.tool()
def get_troubleshooting_steps(topic: str, error_code: str | None = None) -> dict:
    """Approved self-help steps for a topic (and optional error code). No personal data."""
    return backend.get_troubleshooting_steps(topic, error_code)


@mcp.tool()
def get_callback_slots() -> dict:
    """Free callback slots."""
    return backend.get_callback_slots()


@mcp.tool()
def create_case(session_id: str, summary: str) -> dict:
    """Record the complaint as a case for the verified caller."""
    return backend.create_case(session_id, summary)


@mcp.tool()
def schedule_callback(session_id: str, slot: str) -> dict:
    """Book a callback in one of the free slots for the verified caller."""
    return backend.schedule_callback(session_id, slot)


@mcp.tool()
def escalate_to_human(session_id: str, reason: str, priority: str, summary: str,
                      customer_ask: str, suggested_next_step: str,
                      facts: list | None = None, actions_taken: list | None = None,
                      transcript: list | None = None, forced_by: str | None = None) -> dict:
    """Queue a handover to a human agent with full context."""
    return backend.escalate_to_human(session_id, reason, priority, summary, customer_ask,
                                     suggested_next_step, facts, actions_taken, transcript,
                                     forced_by)


@mcp.tool()
def list_handovers() -> dict:
    """Agent console: handover queue, P1 first."""
    return {"handovers": backend.list_handovers()}


@mcp.tool()
def get_handover(handover_id: str) -> dict:
    """Agent console: one handover with transcript."""
    return backend.get_handover(handover_id)


@mcp.tool()
def resolve_handover(handover_id: str) -> dict:
    """Agent console: mark one handover resolved."""
    return backend.resolve_handover(handover_id)


@mcp.tool()
def resolve_all_handovers() -> dict:
    """Agent console: mark every waiting handover resolved."""
    return backend.resolve_all_handovers()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    mcp.run(
        "streamable-http",
        host="0.0.0.0",
        port=port,
        # DNS-rebinding protection: only accept the Host names used inside compose.
        transport_security=TransportSecuritySettings(
            allowed_hosts=[f"backends:{port}", f"localhost:{port}", f"127.0.0.1:{port}"],
        ),
    )
