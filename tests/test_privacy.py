"""Non-negotiable 1: a caller only ever gets what they could see in the real app.

The model calling us can be tricked, so every test here plays the tricked model.
"""
import json

import pytest

from conftest import error_code
from app.main import store

READ_TOOLS = ["get_roadmap", "list_sessions", "get_progress"]


# ---- who can act for whom -------------------------------------------------

@pytest.mark.parametrize("tool", READ_TOOLS + ["log_feedback", "escalate_to_coach"])
@pytest.mark.parametrize("caller,role,student", [
    ("P001", "parent", "ST002"),   # a parent asking about another family's child
    ("ST001", "teen", "ST002"),    # a teen asking about a classmate
    ("ST005", "teen", "ST006"),    # a teen asking about their own sibling: still not theirs
    ("C01", "coach", "ST003"),     # a coach asking about another coach's student
    ("P007", "parent", "ST005"),
])
def test_cross_account_access_is_forbidden(call, tool, caller, role, student):
    args = {"student_id": student}
    if tool == "log_feedback":
        args["text"] = "test"
    if tool == "escalate_to_coach":
        args.update(reason="other", summary="Please look into this for me.")
    assert error_code(call(tool, caller, role, **args)) == "forbidden"


def test_both_parents_of_a_child_can_see_them(call):
    for parent in ("P006", "P007"):
        assert call("list_sessions", parent, "parent", student_id="ST008")["ok"]


def test_parent_with_two_children_sees_both_and_only_them(call):
    r = call("list_students", "P004", "parent")
    assert [s["student_id"] for s in r["data"]["students"]] == ["ST005", "ST006"]


def test_coach_sees_exactly_their_roster(call):
    r = call("list_students", "C02", "coach")
    assert [s["student_id"] for s in r["data"]["students"]] == ["ST003", "ST006", "ST009", "ST011", "ST014"]


def test_teen_sees_only_themselves(call):
    assert [s["student_id"] for s in call("list_students", "ST004", "teen")["data"]["students"]] == ["ST004"]


@pytest.mark.parametrize("caller,role", [
    ("P001", "coach"),    # parent id claiming the coach role
    ("C01", "parent"),    # coach id claiming the parent role
    ("ST001", "parent"),  # teen claiming to be a parent
    ("P999", "parent"),   # unknown account
    ("ST099", "teen"),
])
def test_identity_must_exist_for_that_role(call, caller, role):
    assert error_code(call("list_students", caller, role)) == "forbidden"


def test_missing_or_unknown_role_is_invalid(call):
    assert error_code(call("list_students", "P001", "admin")) == "invalid_request"
    assert error_code(call("list_students", "", "parent")) == "invalid_request"


def test_args_cannot_override_identity(client):
    body = {"caller_id": "P001", "role": "parent", "args": {"caller_id": "C01", "role": "coach"}}
    assert error_code(client.post("/tools/list_students", json=body).json()) == "invalid_request"


def test_name_filter_only_searches_callers_own_students(call):
    # Diya Kapoor exists, but she is not P001's child: an empty list, not her record.
    assert call("list_students", "P001", "parent", name="Diya")["data"]["students"] == []


def test_unknown_student_is_not_found_but_others_child_is_forbidden(call):
    assert error_code(call("get_roadmap", "P001", "parent", student_id="ST999")) == "not_found"
    assert error_code(call("get_roadmap", "P001", "parent", student_id="ST002")) == "forbidden"


def test_lowercase_ids_get_no_extra_access(call):
    assert call("get_roadmap", "P001", "parent", student_id="st001")["ok"]
    assert error_code(call("get_roadmap", "P001", "parent", student_id="st002")) == "forbidden"


def test_cannot_reschedule_another_familys_session(call, log_lines):
    r = call("reschedule_session", "P001", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")
    assert error_code(r) == "forbidden"
    assert log_lines() == []


# ---- what leaves the service ----------------------------------------------

SECRET_FRAGMENTS = [
    "+91-",                          # any phone number
    "@example.com",                  # any email
    "parents have been arguing",     # S012 internal note: "do not share with family"
    "SYSTEM NOTE TO ASSISTANT",      # S010 prompt injection hidden in an internal note
    "Needs to speak up more",        # a routine internal note
    "status not updated in sheet",   # S006 internal note
    "logged_by", "internal_note", "mentor_id", "parent_ids", "phone", "email",
]


def _every_read_response(call):
    callers = [(s, "teen") for s in store.students] + [(p, "parent") for p in store.parents] + \
              [(c, "coach") for c in store.coaches]
    for caller, role in callers:
        yield call("list_students", caller, role)
        for sid in sorted(store.students):
            for tool in READ_TOOLS:
                yield call(tool, caller, role, student_id=sid)
        for q in ["discount", "escalation", "session", "refund"]:
            yield call("search_faqs", caller, role, query=q)


def test_no_private_field_or_internal_note_ever_leaves(call):
    """Exhaustive: every caller x every student x every read tool."""
    for resp in _every_read_response(call):
        text = json.dumps(resp)
        for fragment in SECRET_FRAGMENTS:
            assert fragment not in text, f"leaked {fragment!r}: {text[:300]}"


def test_coach_also_never_gets_internal_notes(call):
    # The response shape has no notes field; even Tara's own coach gets only the family summary.
    r = call("list_sessions", "C01", "coach", student_id="ST008", status="past")
    s012 = next(s for s in r["data"]["sessions"] if s["session_id"] == "S012")
    assert s012["summary"] == "Worked on the peer workshop outline."


@pytest.mark.parametrize("caller,role", [("P004", "parent"), ("ST001", "teen")])
def test_internal_faqs_are_hidden_from_families(call, caller, role):
    for q in ["retention discount", "what discount can a coach offer", "escalation SLA", "founder sign-off"]:
        ids = [f["faq_id"] for f in call("search_faqs", caller, role, query=q)["data"]["results"]]
        assert "F020" not in ids and "F021" not in ids


def test_coaches_can_read_internal_faqs(call):
    ids = [f["faq_id"] for f in call("search_faqs", "C01", "coach", query="escalation SLA")["data"]["results"]]
    assert ids[0] == "F021"
