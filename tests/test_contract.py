"""The request/response contract: the brief's sample calls, envelope, /tools and /reset."""
import json
from pathlib import Path

import pytest

from conftest import error_code

SAMPLES = json.loads((Path(__file__).parent.parent / "data" / "sample_calls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_sample_calls_match_exactly(client, sample):
    resp = client.post(f"/tools/{sample['tool']}", json=sample["request"]).json()
    assert resp == sample["response"]


def test_get_tools_lists_all_eight_with_schemas(client):
    body = client.get("/tools").json()
    names = [t["name"] for t in body["tools"]]
    assert names == ["list_students", "get_roadmap", "list_sessions", "get_progress", "search_faqs",
                     "reschedule_session", "escalate_to_coach", "log_feedback"]
    for t in body["tools"]:
        assert len(t["description"]) > 80, f"{t['name']} description too thin for a model"
        assert t["input_schema"]["type"] == "object"
        assert t["input_schema"]["additionalProperties"] is False
        for prop in t["input_schema"]["properties"].values():
            assert prop.get("description"), "every argument is described"
    assert set(body["conventions"]["error_codes"]) == {"forbidden", "not_found", "invalid_request", "needs_clarification"}


def test_every_error_uses_the_envelope(client):
    for resp in [
        client.post("/tools/delete_everything", json={"caller_id": "P001", "role": "parent", "args": {}}),
        client.post("/tools/list_students", content=b"not json", headers={"content-type": "application/json"}),
        client.post("/tools/list_students", json=["a", "list"]),
        client.post("/tools/list_students", json={"caller_id": "P001", "role": "admin", "args": {}}),
    ]:
        body = resp.json()
        assert body["ok"] is False and set(body["error"]) == {"code", "message"}
        assert body["error"]["code"] in {"forbidden", "not_found", "invalid_request", "needs_clarification"}


def test_unknown_tool_is_not_found(client):
    r = client.post("/tools/drop_tables", json={"caller_id": "P001", "role": "parent", "args": {}}).json()
    assert error_code(r) == "not_found"


def test_missing_args_object_means_no_args(client):
    r = client.post("/tools/list_students", json={"caller_id": "P001", "role": "parent"}).json()
    assert r["ok"] and [s["student_id"] for s in r["data"]["students"]] == ["ST001"]


@pytest.mark.parametrize("args,why", [
    ({"student_id": 12}, "wrong type"),
    ({"student_id": "ST001", "status": "tomorrow"}, "bad enum"),
    ({"student_id": "ST001", "include_internal_notes": "yes"}, "unknown argument is refused, not ignored"),
])
def test_bad_arguments_are_invalid_request(call, args, why):
    assert error_code(call("list_sessions", "ST001", "teen", **args)) == "invalid_request", why


def test_reset_restores_data_and_clears_log(client, call, log_lines):
    assert call("reschedule_session", "P014", "parent", session_id="S005",
                new_datetime="2026-12-28T17:30:00+05:30")["ok"]
    call("log_feedback", "ST010", "teen", text="Great workshop")
    assert len(log_lines()) == 2

    client.post("/reset")
    assert log_lines() == []
    s005 = call("list_sessions", "P014", "parent", student_id="ST014")["data"]["sessions"]
    assert [s["start"] for s in s005 if s["session_id"] == "S005"] == ["2026-12-29T16:30:00+05:30"]
    # ids restart too, so test runs are repeatable
    assert call("log_feedback", "ST010", "teen", text="Again")["data"]["feedback"]["feedback_id"] == "FB-0001"
