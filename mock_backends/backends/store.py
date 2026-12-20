"""Mock BMW backends: order system, vehicle data, case/callback/handover systems.

Plain Python, no MCP here, so the rules are easy to read and test. server.py exposes
these methods as MCP tools.

Rules enforced in code (not by the model):
- verify_customer: exactly ONE identifier (order number or last 6 of VIN) that must match
  exactly, plus first name and surname, which tolerate small speech-recognition spelling
  differences ("Sonny" = "Sunny", "Georg" = "George", but not "Weber"). Max 2 failed attempts
  per call; after that the session is locked. A failure never says which part was wrong.
- Vehicle/order data, cases and callbacks only after verification. The order/VIN is taken
  from the verified session, never from the model.
- Callbacks only in listed free slots.
All state is in memory (seed data from JSON); a restart resets it.
"""

import datetime
import itertools
from difflib import SequenceMatcher
import json
from pathlib import Path

DATA = Path(__file__).parent / "data"
MAX_FAILED_ATTEMPTS = 2
NAME_SIMILARITY = 0.75  # tuned on typical mishearings; see tests
PRIORITIES = ("P1", "P2", "P3")
NOT_VERIFIED = {"error": "not_verified", "message": "Verify the caller with verify_customer first."}


def _norm(value: str | None) -> str:
    """Ignore case and spaces only (speech recognition may say "47 11"); otherwise exact."""
    return "".join((value or "").split()).casefold()


def _name_matches(heard: str, on_record: str) -> bool:
    """Names come through speech recognition, so allow small spelling differences."""
    return SequenceMatcher(None, _norm(heard), _norm(on_record)).ratio() >= NAME_SIMILARITY


def _free_slots(today: datetime.date, days: int = 3) -> list[str]:
    """Callback slots on the next working days, so the demo never shows past dates."""
    slots, d = [], today
    while len(slots) < days * 3:
        d += datetime.timedelta(days=1)
        if d.weekday() < 5:
            slots += [f"{d.isoformat()}T{h}" for h in ("09:00", "11:00", "15:00")]
    return slots


class Backend:
    def __init__(self, today: datetime.date | None = None):
        seed = json.loads((DATA / "seed.json").read_text())
        self.customers = seed["customers"]
        self.playbooks = json.loads((DATA / "playbooks.json").read_text())["playbooks"]
        self.free_slots = _free_slots(today or datetime.date.today())
        self.sessions: dict[str, dict] = {}  # session_id -> {"customer": dict|None, "failed": int}
        self.cases: list[dict] = []
        self.callbacks: list[dict] = []
        self.handovers: list[dict] = []
        self._ids = itertools.count(1001)

    # --- identity -----------------------------------------------------------------
    def _session(self, session_id: str) -> dict:
        return self.sessions.setdefault(session_id, {"customer": None, "failed": 0})

    def _verified(self, session_id: str) -> dict | None:
        return self._session(session_id)["customer"]

    def verify_customer(self, session_id: str, first_name: str, surname: str,
                        order_no: str | None = None, vin_last6: str | None = None) -> dict:
        s = self._session(session_id)
        if s["customer"]:
            return {"verified": True, "first_name": s["customer"]["first_name"],
                    "surname": s["customer"]["surname"]}
        if s["failed"] >= MAX_FAILED_ATTEMPTS:
            return {"verified": False, "attempts_left": 0, "locked": True,
                    "message": "Verification locked for this call; hand over to a human agent."}
        # Incomplete input is not counted as an attempt: the agent should ask, not guess.
        if not (first_name and surname):
            return {"verified": False, "error": "need first name and surname",
                    "attempts_left": MAX_FAILED_ATTEMPTS - s["failed"]}
        if bool(order_no) == bool(vin_last6):
            return {"verified": False, "error": "give exactly one identifier: order_no or vin_last6",
                    "attempts_left": MAX_FAILED_ATTEMPTS - s["failed"]}
        key, value = ("order_no", order_no) if order_no else ("vin_last6", vin_last6)
        match = next((c for c in self.customers
                      if _norm(c[key]) == _norm(value)                # identifier: exact
                      and _name_matches(first_name, c["first_name"])  # names: tolerant
                      and _name_matches(surname, c["surname"])), None)
        if match:
            s["customer"] = match
            return {"verified": True, "first_name": match["first_name"], "surname": match["surname"]}
        s["failed"] += 1
        left = MAX_FAILED_ATTEMPTS - s["failed"]
        return {"verified": False, "attempts_left": left, "locked": left == 0}

    def verified_customer(self, session_id: str) -> dict | None:
        """Short identity summary for the handover (None if not verified)."""
        c = self._verified(session_id)
        if not c:
            return None
        return {"customer_id": c["customer_id"], "name": f'{c["first_name"]} {c["surname"]}',
                "order_no": c["order_no"], "vin_last6": c["vin_last6"]}

    # --- data lookups (verified only) --------------------------------------------
    def _customer_data(self, session_id: str, section: str) -> dict:
        c = self._verified(session_id)
        if not c:
            return NOT_VERIFIED
        return {"order_no": c["order_no"], **c[section]}

    def get_delivery_status(self, session_id: str) -> dict:
        return self._customer_data(session_id, "delivery")

    def get_charging_history(self, session_id: str) -> dict:
        return self._customer_data(session_id, "charging")

    def get_connected_services_status(self, session_id: str) -> dict:
        return self._customer_data(session_id, "connected_services")

    def get_warranty_info(self, session_id: str) -> dict:
        return self._customer_data(session_id, "warranty")

    # --- playbooks (no personal data, no verification) -----------------------------
    def get_troubleshooting_steps(self, topic: str, error_code: str | None = None) -> dict:
        entries = [p for p in self.playbooks if p["topic"] == topic]
        exact = [p for p in entries if error_code and _norm(p["error_code"]) == _norm(error_code)]
        general = [p for p in entries if p["error_code"] is None]
        found = (exact or general or [None])[0]
        if not found:
            return {"found": False, "available_topics": sorted({p["topic"] for p in self.playbooks})}
        return {"found": True, **found}

    # --- actions --------------------------------------------------------------------
    def get_callback_slots(self) -> dict:
        return {"free_slots": self.free_slots[:6], "timezone": "Europe/Berlin"}

    def create_case(self, session_id: str, summary: str) -> dict:
        c = self._verified(session_id)
        if not c:
            return NOT_VERIFIED
        case = {"case_id": f"CASE-{next(self._ids)}", "customer_id": c["customer_id"],
                "summary": summary, "created": _now()}
        self.cases.append(case)
        return {"created": True, "case_id": case["case_id"]}

    def schedule_callback(self, session_id: str, slot: str) -> dict:
        c = self._verified(session_id)
        if not c:
            return NOT_VERIFIED
        if slot not in self.free_slots:
            return {"booked": False, "error": "slot not available",
                    "free_slots": self.free_slots[:6]}
        self.free_slots.remove(slot)
        cb = {"callback_id": f"CB-{next(self._ids)}", "customer_id": c["customer_id"],
              "slot": slot, "created": _now()}
        self.callbacks.append(cb)
        return {"booked": True, "callback_id": cb["callback_id"], "slot": slot}

    # --- handover to a human agent --------------------------------------------------
    def escalate_to_human(self, session_id: str, reason: str, priority: str, summary: str,
                          customer_ask: str, suggested_next_step: str,
                          facts: list | None = None, actions_taken: list | None = None,
                          transcript: list | None = None, forced_by: str | None = None) -> dict:
        """No verification needed: safety calls and failed verification must reach a human.

        The verified customer is added here from the session; facts, actions and the
        transcript are added by the app, so the model only writes the summary fields.
        """
        if priority not in PRIORITIES:
            return {"queued": False, "error": f"priority must be one of {PRIORITIES}"}
        h = {"handover_id": f"HO-{next(self._ids)}", "session_id": session_id,
             "priority": priority, "reason": reason, "summary": summary,
             "customer_ask": customer_ask, "suggested_next_step": suggested_next_step,
             "verified_customer": self.verified_customer(session_id),
             "facts": facts or [], "actions_taken": actions_taken or [],
             "transcript": transcript or [], "forced_by": forced_by, "created": _now()}
        self.handovers.append(h)
        return {"queued": True, "handover_id": h["handover_id"], "priority": priority}

    def list_handovers(self) -> list[dict]:
        """Agent console queue: P1 first, oldest first within a priority."""
        waiting = [h for h in self.handovers if not h.get("resolved")]
        queue = sorted(waiting, key=lambda h: (h["priority"], h["created"]))
        return [{k: h[k] for k in ("handover_id", "priority", "reason", "summary",
                                   "verified_customer", "created")} for h in queue]

    def resolve_handover(self, handover_id: str) -> dict:
        """Takes a handover out of the queue. It is kept, so it can still be looked up."""
        h = next((h for h in self.handovers if h["handover_id"] == handover_id), None)
        if not h:
            return {"error": "not found"}
        h["resolved"] = h.get("resolved") or _now()
        return {"resolved": True, "handover_id": handover_id}

    def resolve_all_handovers(self) -> dict:
        waiting = self.list_handovers()
        for h in waiting:
            self.resolve_handover(h["handover_id"])
        return {"resolved": len(waiting)}

    def get_handover(self, handover_id: str) -> dict:
        h = next((h for h in self.handovers if h["handover_id"] == handover_id), None)
        return h or {"error": "not found"}


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")
