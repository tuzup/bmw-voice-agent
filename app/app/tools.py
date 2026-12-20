"""Runs the tools the model calls, against the mock backends' MCP server.

Only the backend executes tools. This layer:
- accepts only the tools in agent.TOOLS (anything else is refused),
- adds the session ID, so the model can't pick whose data it reads,
- adds transcript, facts and actions to a handover, so the model only writes the summary.
"""

import json
import logging

from mcp import Client

from . import agent, config

log = logging.getLogger("tools")

ACTION_TOOLS = {"verify_customer", "create_case", "schedule_callback", "get_troubleshooting_steps"}
NO_SESSION_TOOLS = {"get_troubleshooting_steps", "get_callback_slots"}


def mcp_client() -> Client:
    """One MCP connection per call, opened when the call starts (no reconnect per tool)."""
    return Client(config.MCP_URL)


def _result(r) -> dict:
    """Tool results arrive as JSON text; backend errors arrive as plain text."""
    if r.is_error:
        return {"error": "backend_error", "detail": r.content[0].text[:200] if r.content else ""}
    if r.structured_content is not None:
        return r.structured_content
    return json.loads(r.content[0].text)


async def call_backend(client: Client, name: str, args: dict) -> dict:
    return _result(await client.call_tool(name, args))


def handover_context(session) -> dict:
    """What our code adds to every handover: facts found, actions taken, full transcript."""
    facts = [{"source": c["name"], "data": c["result"]}
             for c in session.tool_log if c["name"].startswith("get_") and "error" not in c["result"]
             and c["name"] not in ("get_callback_slots", "get_troubleshooting_steps")]
    actions = [{"action": c["name"], "args": c["args"], "result": c["result"]}
               for c in session.tool_log if c["name"] in ACTION_TOOLS]
    return {"facts": facts, "actions_taken": actions, "transcript": list(session.transcript)}


SAY_HANDED_OVER = ("Tell the caller briefly and honestly what happened, and that a colleague "
                   "will take over and contact them.")
SAY_HANDOVER_FAILED = ("Tell the caller honestly that there is a technical problem and the "
                       "handover to a colleague did not work, and ask them to call again later. "
                       "Do NOT say it was passed on.")
NEXT_STEP = {
    "verification_failed_twice": "Verify the caller by other means, then continue with their request.",
    "tool_failure": "Check the failed system and continue the request; the caller was told about the technical problem.",
    "model_failure": "Call the customer back and continue the request; the voice agent failed.",
}


async def force_handover(session, forced_by: str, reason: str) -> dict:
    """P3 handover decided by code, not by the model. Returns what the agent must tell the caller.

    If storing the handover fails, the caller must not hear "I've passed everything on".
    """
    if session.handed_over:
        return {"handover_queued": True, "instruction_for_agent": SAY_HANDED_OVER}
    # The caller's opening request says best what they want (later lines are often "yes").
    first_ask = next((l["text"] for l in session.transcript if l["role"] == "user"), "(not captured)")
    try:
        result = await run_tool(session, "escalate_to_human", {
            "reason": reason, "priority": "P3",
            "summary": f"Automatic handover by the system: {reason}. See transcript for the request.",
            "customer_ask": first_ask, "suggested_next_step": NEXT_STEP[forced_by],
            "forced_by": forced_by})
        queued = result.get("queued") is True
    except Exception:
        log.exception("forced handover failed session=%s", session.id)
        queued = False
    session.handed_over = session.handed_over or queued
    log.warning(json.dumps({"session": session.id, "forced_handover": forced_by, "queued": queued}))
    return {"handover_queued": queued,
            "instruction_for_agent": SAY_HANDED_OVER if queued else SAY_HANDOVER_FAILED}


async def execute(session, name: str, args: dict) -> dict:
    """Run a tool call from the model and apply the hard rules that code (not the model) owns."""
    try:
        result = await run_tool(session, name, args)
    except Exception:
        log.exception("tool failed session=%s tool=%s", session.id, name)
        result = {"error": "tool_failed"}
    # Log before any forced handover, so the handover lists this call too.
    session.tool_log.append({"name": name, "args": args, "result": result})
    if result.get("error") == "missing_arguments":
        return result  # the model can fix this itself by calling again
    failed = result.get("error") in ("tool_failed", "backend_error")

    if name == "escalate_to_human":
        if failed or result.get("queued") is not True:
            return {"queued": False, "error": "handover could not be stored",
                    "instruction_for_agent": SAY_HANDOVER_FAILED}
        session.handed_over = True
        return result
    if failed:
        return {**result, **await force_handover(session, "tool_failure", f"system error in {name}")}
    if name == "verify_customer" and result.get("locked"):
        return {**result, **await force_handover(session, "verification_failed_twice",
                                                 "verification failed twice")}
    return result


async def run_tool(session, name: str, args: dict) -> dict:
    if name not in agent.TOOL_NAMES:
        return {"error": f"unknown tool {name}"}
    # The model sometimes skips required fields; tell it which, so it can call again correctly.
    missing = [p for p in agent.REQUIRED_ARGS[name] if not args.get(p)]
    if missing:
        return {"error": "missing_arguments", "missing": missing}
    if name not in NO_SESSION_TOOLS:
        args = {**args, "session_id": session.id}
    if name == "escalate_to_human":
        args = {**args, **handover_context(session)}
    return await call_backend(session.mcp, name, args)
