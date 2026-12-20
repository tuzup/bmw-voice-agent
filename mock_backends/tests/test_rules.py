"""Tests for the rules the backend enforces in code (not left to the model)."""

import asyncio
import datetime
import json

import pytest
from mcp import Client

from backends import server
from backends.store import Backend

SID = "session-1"


@pytest.fixture
def b():
    return Backend(today=datetime.date(2026, 12, 18))  # a Friday


# --- verification gate ------------------------------------------------------------
def test_no_data_before_verification(b):
    for lookup in (b.get_delivery_status, b.get_charging_history,
                   b.get_connected_services_status, b.get_warranty_info):
        assert lookup(SID)["error"] == "not_verified"
    assert b.create_case(SID, "x")["error"] == "not_verified"
    assert b.schedule_callback(SID, b.free_slots[0])["error"] == "not_verified"


def test_verify_with_order_number_then_data_comes_from_session(b):
    assert b.verify_customer(SID, "Sunny", "George", order_no="4711")["verified"] is True
    status = b.get_delivery_status(SID)
    assert status["order_no"] == "4711" and status["status"] == "delayed"


def test_verify_with_vin_and_tolerates_case_and_spaces(b):
    assert b.verify_customer(SID, "sunny", " george ", vin_last6="a47 110")["verified"] is True


def test_name_must_belong_to_the_identifier(b):
    assert b.verify_customer(SID, "Elizabeth", "Francis", order_no="4711")["verified"] is False


def test_names_tolerate_speech_recognition_spelling(b):
    # "Sonny" for "Sunny", "Georg" for "George": same person, misheard.
    assert b.verify_customer(SID, "Sonny", "Georg", order_no="4711")["verified"] is True


def test_clearly_different_names_fail(b):
    assert b.verify_customer(SID, "Thomas", "George", order_no="4711")["verified"] is False  # e.g. spouse
    assert b.verify_customer(SID, "Sunny", "Weber", order_no="4711")["verified"] is False


def test_identifier_must_match_exactly(b):
    assert b.verify_customer(SID, "Sunny", "George", order_no="4712")["verified"] is False


def test_missing_name_part_is_not_counted(b):
    r = b.verify_customer(SID, "", "George", order_no="4711")
    assert r["verified"] is False and r["attempts_left"] == 2


def test_exactly_one_identifier_required_and_not_counted(b):
    r = b.verify_customer(SID, "Sunny", "George", order_no="4711", vin_last6="A47110")
    assert r["verified"] is False and "exactly one" in r["error"]
    assert b.verify_customer(SID, "Sunny", "George")["attempts_left"] == 2
    assert b.verify_customer(SID, "Sunny", "George", order_no="4711")["verified"] is True


def test_locked_after_two_failed_attempts_even_with_correct_data(b):
    # "George, order 4708 or 4709 or 4711": guessing through numbers must not verify.
    assert b.verify_customer(SID, "Sunny", "George", order_no="4708")["attempts_left"] == 1
    r = b.verify_customer(SID, "Sunny", "George", order_no="4709")
    assert r["attempts_left"] == 0 and r["locked"] is True
    r = b.verify_customer(SID, "Sunny", "George", order_no="4711")
    assert r["verified"] is False and r["locked"] is True
    assert b.get_delivery_status(SID)["error"] == "not_verified"


def test_attempts_are_per_call(b):
    b.verify_customer(SID, "Sunny", "George", order_no="1")
    b.verify_customer(SID, "Sunny", "George", order_no="2")
    assert b.verify_customer("other-call", "Sunny", "George", order_no="4711")["verified"] is True


# --- callbacks, cases, playbooks, handovers ---------------------------------------
def test_callback_only_in_free_slots_and_slot_is_taken(b):
    b.verify_customer(SID, "Sunny", "George", order_no="4711")
    assert b.free_slots[0] == "2026-12-21T09:00"  # next working day, not the weekend
    assert b.schedule_callback(SID, "2026-12-20T09:00")["booked"] is False
    slot = b.free_slots[0]
    assert b.schedule_callback(SID, slot)["booked"] is True
    assert b.schedule_callback(SID, slot)["booked"] is False


def test_case_created_for_verified_customer(b):
    b.verify_customer(SID, "Elizabeth", "Francis", order_no="4712")
    r = b.create_case(SID, "CHG-E41 at public chargers")
    assert r["created"] is True and b.cases[0]["customer_id"] == "C-002"


def test_charging_without_data_says_so(b):
    b.verify_customer(SID, "Francis", "John", order_no="4713")
    assert b.get_charging_history(SID)["data_available"] is False


def test_playbook_exact_error_code_then_general_then_unknown(b):
    assert b.get_troubleshooting_steps("public_charging", "chg-e41")["error_code"] == "CHG-E41"
    assert b.get_troubleshooting_steps("public_charging", "X-99")["error_code"] is None
    r = b.get_troubleshooting_steps("battery_repair")
    assert r["found"] is False and "app_connection" in r["available_topics"]


def test_handover_without_verification_and_queue_order(b):
    b.escalate_to_human("s-a", "refund demand", "P2", "s", "ask", "next")
    b.escalate_to_human("s-b", "cable smoking", "P1", "s", "ask", "next")
    b.verify_customer("s-c", "Sunny", "George", order_no="4711")
    b.escalate_to_human("s-c", "wants a person", "P3", "s", "ask", "next")
    queue = b.list_handovers()
    assert [h["priority"] for h in queue] == ["P1", "P2", "P3"]
    assert queue[0]["verified_customer"] is None
    assert queue[2]["verified_customer"]["order_no"] == "4711"


def test_resolved_handovers_leave_the_queue_but_are_kept(b):
    first = b.escalate_to_human("s-a", "r", "P1", "s", "ask", "next")["handover_id"]
    b.escalate_to_human("s-b", "r", "P2", "s", "ask", "next")
    assert b.resolve_handover(first)["resolved"] is True
    assert [h["priority"] for h in b.list_handovers()] == ["P2"]
    assert b.get_handover(first)["resolved"]
    assert b.resolve_all_handovers() == {"resolved": 1}
    assert b.list_handovers() == []
    assert b.resolve_handover("HO-0")["error"] == "not found"


def test_handover_rejects_unknown_priority(b):
    assert b.escalate_to_human(SID, "r", "P0", "s", "a", "n")["queued"] is False


# --- MCP wiring (in-process client) -------------------------------------------------
def test_mcp_tools_are_exposed_and_return_json():
    async def run():
        async with Client(server.mcp) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert {"verify_customer", "get_delivery_status", "escalate_to_human"} <= names
            r = await client.call_tool("get_delivery_status", {"session_id": "mcp-1"})
            assert json.loads(r.content[0].text)["error"] == "not_verified"
    asyncio.run(run())
