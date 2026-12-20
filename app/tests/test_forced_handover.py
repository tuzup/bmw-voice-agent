"""Tests for the rules the app enforces in code: forced handovers, honest failure messages,
session ID injection. They use the real mock backend in-process (no Docker, no OpenAI)."""

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import Client

sys.path.insert(0, str(Path(__file__).parents[2] / "mock_backends"))
from backends import server  # noqa: E402
from backends.store import Backend  # noqa: E402

from app import tools  # noqa: E402
from app.realtime import CallSession  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_backend():
    server.backend = Backend()


async def with_session(fn, client=None):
    async with Client(server.mcp) as real:
        session = CallSession()
        session.mcp = client or real
        session.transcript.append({"role": "user", "text": "My car is late."})
        return await fn(session)


class BrokenClient:
    """Fails for the named tools (or all tools) like a crashed backend would."""

    def __init__(self, real, broken=None):
        self.real, self.broken = real, broken

    async def call_tool(self, name, args):
        if self.broken is None or name in self.broken:
            raise ConnectionError("backend down")
        return await self.real.call_tool(name, args)


def run(coro):
    return asyncio.run(coro)


def test_two_failed_verifications_force_one_p3_handover():
    async def scenario(s):
        await tools.execute(s, "verify_customer", {"first_name": "Sunny", "surname": "George", "order_no": "1"})
        r = await tools.execute(s, "verify_customer", {"first_name": "Sunny", "surname": "George", "order_no": "2"})
        await tools.execute(s, "verify_customer", {"first_name": "Sunny", "surname": "George", "order_no": "3"})
        return r
    r = run(with_session(scenario))
    assert r["locked"] and r["handover_queued"] is True
    queue = server.backend.list_handovers()
    assert len(queue) == 1 and queue[0]["priority"] == "P3"
    assert server.backend.handovers[0]["forced_by"] == "verification_failed_twice"
    h = server.backend.handovers[0]
    assert [x["args"]["order_no"] for x in h["actions_taken"]] == ["1", "2"]  # both attempts listed
    assert h["customer_ask"] == "My car is late."


def test_tool_failure_forces_handover_with_honest_message():
    async def scenario(s):
        s.mcp = BrokenClient(s.mcp, broken={"get_troubleshooting_steps"})
        return await tools.execute(s, "get_troubleshooting_steps", {"topic": "home_charging"})
    r = run(with_session(scenario))
    assert r["error"] == "tool_failed" and r["handover_queued"] is True
    assert server.backend.handovers[0]["forced_by"] == "tool_failure"


def test_if_storing_the_handover_fails_the_caller_is_not_told_it_was_passed_on():
    async def scenario(s):
        s.mcp = BrokenClient(s.mcp)  # everything down, including the handover system
        return await tools.execute(s, "get_troubleshooting_steps", {"topic": "home_charging"})
    r = run(with_session(scenario))
    assert r["handover_queued"] is False
    assert "Do NOT say it was passed on" in r["instruction_for_agent"]
    assert server.backend.handovers == []


def test_model_handover_that_cannot_be_stored_reports_failure():
    async def scenario(s):
        s.mcp = BrokenClient(s.mcp, broken={"escalate_to_human"})
        return await tools.execute(s, "escalate_to_human", {
            "reason": "refund", "priority": "P2", "summary": "s", "customer_ask": "a",
            "suggested_next_step": "n"})
    r = run(with_session(scenario))
    assert r["queued"] is False and "Do NOT say" in r["instruction_for_agent"]


def test_handover_gets_transcript_and_facts_added_by_code():
    async def scenario(s):
        for name, args in [("verify_customer", {"first_name": "Sunny", "surname": "George", "order_no": "4711"}),
                           ("get_delivery_status", {})]:
            await tools.execute(s, name, args)  # execute() logs the call
        return await tools.execute(s, "escalate_to_human", {
            "reason": "compensation", "priority": "P2", "summary": "s", "customer_ask": "a",
            "suggested_next_step": "n"})
    assert run(with_session(scenario))["queued"] is True
    h = server.backend.handovers[0]
    assert h["verified_customer"]["order_no"] == "4711"
    assert [f["source"] for f in h["facts"]] == ["get_delivery_status"]
    assert h["transcript"][0]["text"] == "My car is late."


def test_model_cannot_choose_the_session():
    async def scenario(s):
        server.backend.verify_customer("someone-else", "Sunny", "George", order_no="4711")
        return await tools.execute(s, "get_delivery_status", {"session_id": "someone-else"})
    assert run(with_session(scenario))["error"] == "not_verified"


def test_missing_arguments_and_unknown_tools_do_not_force_a_handover():
    async def scenario(s):
        a = await tools.execute(s, "escalate_to_human", {"reason": "x"})
        b = await tools.execute(s, "issue_refund", {})
        return a, b
    a, b = run(with_session(scenario))
    assert a == {"error": "missing_arguments",
                 "missing": ["priority", "summary", "customer_ask", "suggested_next_step"]}
    assert b["error"].startswith("unknown tool")
    assert server.backend.handovers == []


def test_model_failure_is_handled_once_even_if_handover_storage_is_down():
    from app import realtime

    class FakeWs:
        def __init__(self):
            self.sent = []

        async def send(self, data):
            self.sent.append(data)

    async def scenario(s):
        s.mcp = BrokenClient(s.mcp)  # backends down too
        s.ws = FakeWs()
        failed = {"status": "failed", "output": [], "status_details": {"error": "x"}}
        for _ in range(3):
            await realtime.handle_response_done(s, failed)
        return s.ws.sent

    sent = run(with_session(scenario))
    assert len(sent) == 1  # one honest message, no retry loop
    assert "Do NOT say it was passed on" in sent[0]


def test_interrupted_response_is_not_a_failure():
    from app import realtime

    async def scenario(s):
        await realtime.handle_response_done(
            s, {"status": "cancelled", "status_details": {"reason": "turn_detected"}, "output": []})
        return s
    s = run(with_session(scenario))
    assert not s.model_failure_handled and server.backend.handovers == []
