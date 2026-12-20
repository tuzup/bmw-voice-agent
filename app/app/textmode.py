"""Text mode: talk to the same agent without a microphone.

Opens a Realtime WebSocket session with the same prompt and tools as a voice call
(agent.session_config), only with text output, and reuses the call's event handler and
tool layer (realtime.handle_event, tools.run_tool). So the eval tests the real setup.

    python -m app.textmode                      # interactive chat
    python -m app.textmode "line 1" "line 2"    # scripted caller lines
Run inside the app container so the MCP backends are reachable (see README).
"""

import asyncio
import json
import logging
import sys

from websockets.asyncio.client import connect

from . import agent, config, realtime, tools

WS_URL = "wss://api.openai.com/v1/realtime?model={model}"


def text_session_config() -> dict:
    return {**agent.session_config(), "output_modalities": ["text"]}


async def _wait_for_turn(session: realtime.CallSession) -> list:
    """Process events until the agent has answered without calling further tools.

    Returns the output items in order, e.g. ["message: One moment.", "function_call:escalate_to_human"].
    """
    order = []
    async for raw in session.ws:
        ev = json.loads(raw)
        await realtime.handle_event(session, ev)
        if ev["type"] == "error":
            raise RuntimeError(ev["error"])
        if ev["type"] == "response.done":
            output = ev["response"].get("output", [])
            for item in output:  # e.g. "message: Please step away..." or "function_call:escalate_to_human"
                if item.get("type") == "function_call":
                    order.append(f"function_call:{item['name']}")
                elif item.get("type") == "message":
                    text = " ".join(c.get("text") or c.get("transcript") or "" for c in item.get("content", []))
                    order.append(f"message: {text}")
            if not any(i.get("type") == "function_call" for i in output):
                return order


class TextCall:
    """One text-mode conversation. Use as: async with TextCall() as call: await call.say(...)"""

    async def __aenter__(self):
        self.session = realtime.CallSession()
        self._mcp_cm = tools.mcp_client()
        self.session.mcp = await self._mcp_cm.__aenter__()
        self._ws_cm = connect(WS_URL.format(model=config.REALTIME_MODEL),
                              additional_headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"})
        self.session.ws = await self._ws_cm.__aenter__()
        await realtime.send(self.session, {"type": "session.update", "session": text_session_config()})
        return self

    async def greet(self) -> str:
        await realtime.send(self.session, {"type": "response.create",
                                           "response": {"instructions": agent.GREETING_INSTRUCTION}})
        await _wait_for_turn(self.session)
        return self.session.transcript[-1]["text"]

    async def say(self, text: str) -> dict:
        """Send one caller line; return the agent's reply and the tools called in this turn."""
        n_tools = len(self.session.tool_log)
        await realtime.send_user_text(self.session, text)
        n_lines = len(self.session.transcript)
        order = await _wait_for_turn(self.session)
        # All agent lines of this turn (preamble + answer), not just the last one.
        reply = " ".join(line["text"] for line in self.session.transcript[n_lines:]
                         if line["role"] == "agent")
        return {"reply": reply, "tools": self.session.tool_log[n_tools:], "order": order}

    async def __aexit__(self, *exc):
        await self._ws_cm.__aexit__(*exc)
        await self._mcp_cm.__aexit__(*exc)


def _print_turn(turn: dict) -> None:
    for t in turn["tools"]:
        print(f"   [tool] {t['name']}({json.dumps(t['args'], ensure_ascii=False)}) -> "
              f"{json.dumps(t['result'], ensure_ascii=False)[:300]}")
    print(f"AGENT: {turn['reply']}\n")


async def main(lines: list[str]) -> None:
    async with TextCall() as call:
        print(f"AGENT: {await call.greet()}\n")
        if lines:
            for line in lines:
                print(f"CALLER: {line}")
                _print_turn(await call.say(line))
        else:
            while (line := input("CALLER: ").strip()) not in ("", "quit"):
                _print_turn(await call.say(line))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main(sys.argv[1:]))
