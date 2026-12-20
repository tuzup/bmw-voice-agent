"""FastAPI app: serves the UI, relays the WebRTC offer, streams call events to the UI."""

import asyncio
import json
import logging
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, realtime, tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# Keep the terminal readable during a demo: no per-request HTTP client lines, and no access
# lines for the console's 3-second polling. Call, tool and handover lines stay.
for noisy in ("httpx", "httpx2", "mcp"):
    logging.getLogger(noisy).setLevel(logging.WARNING)


class _SkipPolling(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/handovers" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_SkipPolling())

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="BMW complaint voice agent")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_stale_ui(request: Request, call_next):
    """Always revalidate UI files, so a rebuild is never hidden by the browser cache."""
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path in ("/", "/console"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
def call_page():
    return FileResponse(STATIC / "call.html")


@app.get("/console")
def console_page():
    return FileResponse(STATIC / "console.html")


async def backend(name: str, args: dict) -> dict:
    """Short-lived MCP connection for the console (calls keep their own open connection)."""
    async with tools.mcp_client() as client:
        return await tools.call_backend(client, name, args)


@app.get("/api/handovers")
async def list_handovers():
    """Handover queue for the agent console, P1 first."""
    return await backend("list_handovers", {})


@app.get("/api/handovers/{handover_id}")
async def get_handover(handover_id: str):
    return await backend("get_handover", {"handover_id": handover_id})


@app.post("/api/handovers/resolve-all")
async def resolve_all_handovers():
    return await backend("resolve_all_handovers", {})


@app.post("/api/handovers/{handover_id}/resolve")
async def resolve_handover(handover_id: str):
    return await backend("resolve_handover", {"handover_id": handover_id})


@app.post("/api/calls")
async def create_call(request: Request):
    """Body: the browser's SDP offer. Returns our session ID and OpenAI's SDP answer."""
    if not config.OPENAI_API_KEY:
        raise HTTPException(500, "OPENAI_API_KEY is not set (see .env.example)")
    offer = (await request.body()).decode()
    try:
        session, answer = await realtime.create_call(offer)
    except realtime.OfferRejected as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, f"OpenAI refused the call ({e.response.status_code}), see server log")
    realtime.start_sideband(session)
    return {"session_id": session.id, "sdp": answer}


def get_session(session_id: str) -> realtime.CallSession:
    session = realtime.SESSIONS.get(session_id)
    if not session:
        raise HTTPException(404, "unknown session")
    return session


class TextIn(BaseModel):
    text: str


@app.post("/api/calls/{session_id}/text")
async def send_text(session_id: str, body: TextIn):
    session = get_session(session_id)
    if session.ws is None:
        raise HTTPException(409, "call is not connected")
    await realtime.send_user_text(session, body.text)
    return {"ok": True}


@app.post("/api/calls/{session_id}/hangup")
async def hang_up(session_id: str):
    await realtime.hang_up(get_session(session_id))
    return {"ok": True}


@app.get("/api/calls/{session_id}/events")
async def events(session_id: str):
    """Server-sent events: transcript lines, tool calls and status for the call page."""
    session = get_session(session_id)
    queue: asyncio.Queue = asyncio.Queue()
    # Replay what happened before the page subscribed (e.g. the greeting).
    for line in session.transcript:
        queue.put_nowait({"type": "transcript", **line})
    for call in session.tool_log:
        queue.put_nowait({"type": "tool", **call})
    session.subscribers.append(queue)

    async def stream():
        try:
            while True:
                event = await queue.get()
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            session.subscribers.remove(queue)

    return StreamingResponse(stream(), media_type="text/event-stream")
