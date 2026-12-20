"""Voice call plumbing: create the WebRTC call at OpenAI and run the server-side
("sideband") connection that executes tools.

Flow:
1. Browser sends its WebRTC offer (SDP) to our server.
2. create_call() forwards it to OpenAI with the API key (key never reaches the browser)
   and gets back the answer SDP plus the call_id.
3. run_sideband() attaches to the same call over a WebSocket. Every tool call is
   executed here, and transcripts are pushed to the browser via server-sent events.
"""

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from . import agent, config, tools

log = logging.getLogger("realtime")


@dataclass
class CallSession:
    # The session ID is created by the server only; the browser never chooses it.
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    call_id: str = ""
    transcript: list = field(default_factory=list)  # [{"role", "text"}]
    tool_log: list = field(default_factory=list)  # [{"name", "args", "result"}]
    subscribers: list = field(default_factory=list)  # asyncio.Queue per open UI stream
    ws: object = None
    mcp: object = None  # MCP client to the mock backends, open for the whole call
    handed_over: bool = False  # at most one handover per call
    model_failure_handled: bool = False  # react to a model failure once, never in a loop
    started: float = field(default_factory=time.time)
    turn: dict | None = None  # the open turn, for the one-line-per-turn log
    turns: int = 0

    def publish(self, event: dict) -> None:
        for q in self.subscribers:
            q.put_nowait(event)


SESSIONS: dict[str, CallSession] = {}


class OfferRejected(ValueError):
    pass


def check_offer(sdp: str) -> None:
    """Refuse offers that open a WebRTC data channel.

    Without a data channel the browser cannot send events to OpenAI (no session.update,
    no fake tool results). All control goes through our server's sideband connection.
    """
    if "m=application" in sdp:
        raise OfferRejected("data channels are not allowed")
    if "m=audio" not in sdp:
        raise OfferRejected("offer has no audio")


async def create_call(offer_sdp: str) -> tuple[CallSession, str]:
    """Forward the browser's offer to OpenAI. Returns the session and the answer SDP."""
    check_offer(offer_sdp)
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            config.OPENAI_CALLS_URL,
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
            files={
                "sdp": (None, offer_sdp),
                "session": (None, json.dumps(agent.session_config())),
            },
        )
    if r.is_error:
        log.error("create call failed: %s %s", r.status_code, r.text[:500])
        r.raise_for_status()
    session = CallSession()
    # Location: /v1/realtime/calls/rtc_xxx
    session.call_id = r.headers["location"].rstrip("/").split("/")[-1]
    SESSIONS[session.id] = session
    return session, r.text


async def send(session: CallSession, event: dict) -> None:
    await session.ws.send(json.dumps(event))


async def send_user_text(session: CallSession, text: str) -> None:
    """Text box fallback: typed text goes into the same call through the server."""
    session.transcript.append({"role": "user", "text": text})
    session.publish({"type": "transcript", "role": "user", "text": text, "typed": True})
    start_turn(session)
    await send(session, {
        "type": "conversation.item.create",
        "item": {"type": "message", "role": "user",
                 "content": [{"type": "input_text", "text": text}]},
    })
    await send(session, {"type": "response.create"})


async def run_sideband(session: CallSession) -> None:
    url = config.OPENAI_SIDEBAND_URL.format(call_id=session.call_id)
    headers = {"Authorization": f"Bearer {config.OPENAI_API_KEY}"}
    try:
        async with tools.mcp_client() as mcp:
            session.mcp = mcp
            # Catch the hang-up inside the MCP block: otherwise the MCP client's task group
            # re-raises it wrapped in an ExceptionGroup.
            try:
                async with connect(url, additional_headers=headers) as ws:
                    session.ws = ws
                    session.publish({"type": "status", "text": "connected"})
                    # The agent speaks first (greeting with AI disclosure).
                    start_turn(session)
                    await send(session, {"type": "response.create",
                                         "response": {"instructions": agent.GREETING_INSTRUCTION}})
                    async for raw in ws:
                        await handle_event(session, json.loads(raw))
            except ConnectionClosed:
                # OpenAI often drops the socket without a close frame when the call ends: normal hang-up.
                log.info("sideband closed session=%s", session.id)
    except Exception:
        log.exception("sideband error session=%s", session.id)
    finally:
        session.ws = None
        session.publish({"type": "status", "text": "ended"})


async def handle_event(session: CallSession, ev: dict) -> None:
    t = ev.get("type")
    if t == "input_audio_buffer.speech_stopped":
        start_turn(session)
    elif t in ("response.output_audio_transcript.delta", "response.output_text.delta"):
        turn = session.turn
        if turn and turn["latency_ms"] is None:  # first output of this turn
            turn["latency_ms"] = round((time.monotonic() - turn["start"]) * 1000)
    elif t == "conversation.item.input_audio_transcription.completed":
        text = ev.get("transcript", "").strip()
        if text:
            session.transcript.append({"role": "user", "text": text})
            session.publish({"type": "transcript", "role": "user", "text": text})
    elif t in ("response.output_audio_transcript.done", "response.output_text.done"):
        text = ev.get("transcript") or ev.get("text") or ""
        session.transcript.append({"role": "agent", "text": text})
        session.publish({"type": "transcript", "role": "agent", "text": text})
    elif t == "response.done":
        await handle_response_done(session, ev["response"])
    elif t == "error":
        log.error("realtime error session=%s %s", session.id, ev.get("error"))


async def handle_response_done(session: CallSession, response: dict) -> None:
    """Execute every function call in the finished response, then ask for the next reply.

    Waiting for response.done (instead of reacting to each function call event) means
    a response with several tool calls is answered with one follow-up response.
    """
    # Interruptions end as "cancelled" (reason turn_detected) and are normal; only "failed" is a failure.
    if response.get("status") == "failed":
        await handle_model_failure(session, response)
        return
    if response.get("status") == "incomplete":
        log.warning("incomplete response session=%s %s", session.id, response.get("status_details"))
    calls = [i for i in response.get("output", []) if i.get("type") == "function_call"]
    if not calls:
        end_turn(session, response.get("status"))
        return
    for call in calls:
        args = json.loads(call.get("arguments") or "{}")
        t0 = time.monotonic()
        result = await tools.execute(session, call["name"], args)
        tool_ms = round((time.monotonic() - t0) * 1000)
        session.publish({"type": "tool", "name": call["name"], "args": args, "result": result})
        if session.turn:
            session.turn["tools"].append({"name": call["name"], "args": args, "result": result,
                                          "ms": tool_ms})
        await send(session, {
            "type": "conversation.item.create",
            "item": {"type": "function_call_output", "call_id": call["call_id"],
                     "output": json.dumps(result)},
        })
    await send(session, {"type": "response.create"})


# --- one structured log line per turn ------------------------------------------------
# A turn runs from the caller finishing (speech stopped or text sent) until the agent's
# final answer (a response without tool calls). Note: logs contain personal data (local only).

def start_turn(session: CallSession) -> None:
    if session.turn and session.turn["tools"]:  # caller spoke before the agent finished
        end_turn(session, "superseded")
    session.turns += 1
    session.turn = {"n": session.turns, "start": time.monotonic(), "latency_ms": None, "tools": []}


def _escalation(tool_calls: list) -> dict | None:
    for c in tool_calls:
        if c["name"] == "escalate_to_human":
            return {"priority": c["args"].get("priority"), "reason": c["args"].get("reason"),
                    "queued": c["result"].get("queued") is True}
        if "handover_queued" in c["result"]:  # forced by code
            return {"priority": "P3", "reason": f"forced after {c['name']}",
                    "queued": c["result"]["handover_queued"]}
    return None


def end_turn(session: CallSession, status: str | None) -> None:
    turn, session.turn = session.turn, None
    if not turn:
        return
    log.info(json.dumps({
        "event": "turn", "session": session.id, "turn": turn["n"], "status": status,
        "latency_ms": turn["latency_ms"],
        "duration_ms": round((time.monotonic() - turn["start"]) * 1000),
        "tools": turn["tools"], "escalation": _escalation(turn["tools"]),
    }, ensure_ascii=False))


async def hang_up(session: CallSession) -> None:
    """End the call at OpenAI, so it doesn't stay open after the browser leaves."""
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(
            config.OPENAI_HANGUP_URL.format(call_id=session.call_id),
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
        )
    if r.is_error:
        log.warning("hangup failed session=%s: %s %s", session.id, r.status_code, r.text[:200])


async def handle_model_failure(session: CallSession, response: dict) -> None:
    """The model failed to answer: hand over (P3) and try once to tell the caller honestly."""
    log.error("model failure session=%s %s", session.id, response.get("status_details"))
    # Once only: if the model keeps failing (or the handover can't be stored), don't keep
    # asking it for new responses.
    if session.model_failure_handled:
        return
    session.model_failure_handled = True
    outcome = await tools.force_handover(session, "model_failure", "the voice agent failed to respond")
    session.publish({"type": "tool", "name": "forced_handover", "args": {"forced_by": "model_failure"},
                     "result": outcome})
    await send(session, {"type": "response.create",
                         "response": {"instructions": outcome["instruction_for_agent"]}})


def start_sideband(session: CallSession) -> None:
    asyncio.create_task(run_sideband(session))
