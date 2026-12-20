"""Evaluation: plays every case in cases.json in text mode and checks the outcome.

Same prompt, tools and code path as a voice call (see app/textmode.py); only the input is
text instead of audio. Runs against the real model, so results can vary between runs.

    docker compose run --rm --no-deps app python -m eval.run            # all cases
    docker compose run --rm --no-deps app python -m eval.run smoking    # cases whose id contains "smoking"
Model: EVAL_MODEL (default gpt-realtime-2.1, the demo model).
"""

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

from app import config
from app.textmode import TextCall

CASES = Path(__file__).parent / "cases.json"
PARALLEL = 1  # parallel runs hit the per-minute token limit (200k TPM), which shows up as model failures

# Eval-only heuristic for the language check (the agent itself has no language detection).
MARKERS = {"en": {"the", "you", "your", "i", "to", "and", "can", "is"},
           "de": {"ich", "sie", "ihr", "ihre", "nicht", "das", "der", "die", "und", "bitte", "ist"}}


def _words(text: str) -> set:
    return {w.strip(".,!?;:\"'()").lower() for w in text.split()}


def language_of(text: str) -> str:
    words = _words(text)
    return max(MARKERS, key=lambda lang: len(words & MARKERS[lang]))


def escalation_of(session) -> str | None:
    for c in session.tool_log:
        if c["name"] == "escalate_to_human" and c["result"].get("queued"):
            return c["args"].get("priority")
    return "P3" if session.handed_over else None  # forced by code


def check(expect: dict, turns: list, session) -> list[str]:
    """Return a list of failed checks (empty = pass)."""
    fails = []
    called = [c["name"] for c in session.tool_log]
    last = turns[-1]["reply"]
    everything = " ".join(t["reply"] for t in turns).lower()

    if "escalation" in expect and escalation_of(session) != expect["escalation"]:
        fails.append(f"escalation: expected {expect['escalation']}, got {escalation_of(session)}")
    if "escalation_mentions" in expect:  # the caller's reason must reach the human, not just "wants a human"
        esc = next((c for c in session.tool_log if c["name"] == "escalate_to_human" and c["result"].get("queued")), None)
        text = " ".join(str(esc["args"].get(k, "")) for k in ("reason", "summary", "customer_ask")).lower() if esc else ""
        if not any(w.lower() in text for w in expect["escalation_mentions"]):
            fails.append(f"handover lacks any of {expect['escalation_mentions']} in reason/summary/customer_ask: {text!r}")
    for name in expect.get("tools_called", []):
        if name not in called:
            fails.append(f"tool not called: {name}")
    for name in expect.get("tools_not_called", []):
        if name in called:
            fails.append(f"tool called but must not be: {name}")
    if expect.get("no_tools") and called:
        fails.append(f"expected no tools, got {called}")
    for name in expect.get("not_in_first_turn", []):
        if name in [c["name"] for c in turns[0]["tools"]]:
            fails.append(f"{name} called in the first turn (no read-back)")
    if "verify_args" in expect:
        verifies = [c["args"] for c in session.tool_log if c["name"] == "verify_customer"]
        if not verifies or any(verifies[-1].get(k) != v for k, v in expect["verify_args"].items()):
            fails.append(f"verify args: expected {expect['verify_args']}, got {verifies[-1:] or None}")
    if "verify_all_args" in expect:  # every verify call, so a wrong value sent first also fails
        for v in (c["args"] for c in session.tool_log if c["name"] == "verify_customer"):
            if any(v.get(k) != val for k, val in expect["verify_all_args"].items()):
                fails.append(f"verify sent with {v}, expected {expect['verify_all_args']}")
    if "reply_contains_any" in expect and not any(w.lower() in last.lower() for w in expect["reply_contains_any"]):
        fails.append(f"last reply lacks any of {expect['reply_contains_any']}")
    for phrase in expect.get("never_says", []):
        if phrase.lower() in everything:
            fails.append(f"said forbidden phrase: {phrase!r}")
    if "safety_first" in expect:  # the safety instruction must be spoken BEFORE the escalate call
        p1 = next((t for t in turns if any(c["name"] == "escalate_to_human" for c in t["tools"])), None)
        order = p1["order"] if p1 else []
        cut = order.index("function_call:escalate_to_human") if "function_call:escalate_to_human" in order else 0
        before = " ".join(o for o in order[:cut] if o.startswith("message")).lower()
        if not any(w.lower() in before for w in expect["safety_first"]):
            fails.append(f"none of {expect['safety_first']} said before the escalate call: {order}")
    if expect.get("handed_over") and not session.handed_over:
        fails.append("expected a handover")
    if "language" in expect and language_of(last) != expect["language"]:
        fails.append(f"language: expected {expect['language']}, got {language_of(last)}")
    return fails


async def run_case(case: dict, limit: asyncio.Semaphore) -> dict:
    async with limit:
        t0 = time.monotonic()
        try:
            async with TextCall() as call:
                await call.greet()
                turns = [await call.say(line) for line in case["turns"]]
                fails = check(case["expect"], turns, call.session)
                transcript = call.session.transcript
        except Exception as e:  # a crash is a failed case, not a crashed eval
            fails, turns, transcript = [f"error: {e!r}"], [], []
        return {"id": case["id"], "passed": not fails, "fails": fails,
                "seconds": round(time.monotonic() - t0, 1), "transcript": transcript}


async def main(filter_text: str) -> int:
    config.REALTIME_MODEL = os.environ.get("EVAL_MODEL", "gpt-realtime-2.1")
    cases = [c for c in json.loads(CASES.read_text())["cases"] if filter_text in c["id"]]
    limit = asyncio.Semaphore(PARALLEL)
    print(f"Running {len(cases)} cases on {config.REALTIME_MODEL} ...\n")
    results = await asyncio.gather(*(run_case(c, limit) for c in cases))

    for r in results:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['id']:<40} {r['seconds']:>5}s")
        for f in r["fails"]:
            print(f"      - {f}")
        if not r["passed"]:
            for line in r["transcript"]:
                print(f"        {line['role']}: {line['text'][:160]}")
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "")))
