"""Non-negotiable 2: no wrong answers presented as right.

Each test pins one thing we found while reading data/ and the decision we made about it.
"now" is 2026-12-21T10:00:00+05:30 (meta.json).
"""
from conftest import error_code


def sessions(call, caller, role, student, status=None):
    args = {"student_id": student}
    if status:
        args["status"] = status
    r = call("list_sessions", caller, role, **args)
    assert r["ok"], r
    return r["data"]["sessions"]


def ids(items, key="session_id"):
    return [i[key] for i in items]


# ---- sessions -------------------------------------------------------------

def test_utc_session_later_today_is_upcoming_and_shown_in_ist(call):
    # S007 is stored as 06:00Z = 11:30 IST today, 90 minutes after "now". A naive string
    # comparison with "2026-12-21T10:00" would get this right only by luck; a date-only one would not.
    up = sessions(call, "ST007", "teen", "ST007", "upcoming")
    assert up[0]["session_id"] == "S007"
    assert up[0]["start"] == "2026-12-21T11:30:00+05:30"


def test_utc_session_yesterday_is_past(call):
    past = sessions(call, "P010", "parent", "ST010", "past")
    s008 = next(s for s in past if s["session_id"] == "S008")
    assert s008["start"] == "2026-12-20T18:00:00+05:30"
    assert "S008" not in ids(sessions(call, "P010", "parent", "ST010", "upcoming"))


def test_upcoming_is_sorted_and_first_is_the_next_session(call):
    up = sessions(call, "P004", "parent", "ST006", "upcoming")
    assert ids(up) == ["S003", "S004", "S036"]
    starts = [s["start"] for s in up]
    assert starts == sorted(starts)


def test_cancelled_session_is_not_upcoming_but_is_in_full_list(call):
    assert ids(sessions(call, "P005", "parent", "ST004", "upcoming")) == ["S028"]
    everything = sessions(call, "P005", "parent", "ST004")
    s009 = next(s for s in everything if s["session_id"] == "S009")
    assert s009["status"] == "cancelled"


def test_stale_scheduled_session_is_past_and_flagged(call):
    # S006 was on 15 Dec, still "scheduled" in the sheet. It must not show up as upcoming,
    # and the record carries a caveat rather than pretending it is still to come.
    assert "S006" not in ids(sessions(call, "P002", "parent", "ST002", "upcoming"))
    s006 = next(s for s in sessions(call, "P002", "parent", "ST002", "past") if s["session_id"] == "S006")
    assert s006["status"] == "scheduled" and "not confirmed" in s006["status_note"]


def test_duplicate_session_row_appears_once(call):
    assert ids(sessions(call, "P012", "parent", "ST012")).count("S057") == 1


def test_empty_and_null_summaries_are_null(call):
    s011 = next(s for s in sessions(call, "P009", "parent", "ST009") if s["session_id"] == "S011")
    assert s011["summary"] is None
    s001 = sessions(call, "ST001", "teen", "ST001", "upcoming")[0]
    assert s001["summary"] is None


def test_session_booked_in_winter_break_is_flagged(call):
    # S068 is on 3 Jan, inside the 30 Dec - 3 Jan break (FAQ F016). We report it, with a caveat.
    s068 = sessions(call, "P015", "parent", "ST015", "upcoming")[0]
    assert s068["session_id"] == "S068" and "winter break" in s068["status_note"]


def test_student_with_no_upcoming_sessions_gets_empty_list(call):
    assert sessions(call, "P013", "parent", "ST013", "upcoming") == []


# ---- progress -------------------------------------------------------------

def test_progress_dates_in_dd_mm_yyyy_are_normalised_and_sorted(call):
    entries = call("get_progress", "P002", "parent", student_id="ST002")["data"]["entries"]
    assert [e["date"] for e in entries] == sorted(e["date"] for e in entries)
    l006 = next(e for e in entries if e["log_id"] == "L006")
    assert l006["date"] == "2026-12-17"   # stored as 17/12/2026


def test_progress_range_is_inclusive_and_uses_real_dates(call):
    # L006 (17/12/2026) must be found by a December range: string comparison would miss it.
    r = call("get_progress", "P002", "parent", student_id="ST002", **{"from": "2026-12-17", "to": "2026-12-17"})
    assert ids(r["data"]["entries"], "log_id") == ["L006"]


def test_progress_entry_with_lowercase_student_id_is_included(call):
    entries = call("get_progress", "P003", "parent", student_id="ST003")["data"]["entries"]
    assert "L010" in ids(entries, "log_id")
    assert all(e["student_id"] == "ST003" for e in entries)


def test_ambiguous_dd_mm_date_read_in_indian_order(call):
    # 09/11/2026 is read as 9 November (the file also has 17/12/2026, which only works as DD/MM).
    r = call("get_progress", "P011", "parent", student_id="ST011", **{"from": "2026-11-09", "to": "2026-11-09"})
    assert ids(r["data"]["entries"], "log_id") == ["L042"]


def test_progress_range_validation(call):
    assert error_code(call("get_progress", "P001", "parent", student_id="ST001",
                           **{"from": "2026-12-10", "to": "2026-11-01"})) == "invalid_request"
    assert error_code(call("get_progress", "P001", "parent", student_id="ST001",
                           **{"from": "last month"})) == "invalid_request"
    assert error_code(call("get_progress", "P001", "parent", student_id="ST001",
                           **{"from": "17/12/2026"})) == "invalid_request"


def test_empty_range_is_an_empty_list_not_an_error(call):
    r = call("get_progress", "P001", "parent", student_id="ST001", **{"from": "2026-12-01"})
    assert r["ok"] and r["data"]["entries"] == []


# ---- roadmaps -------------------------------------------------------------

def test_new_student_without_roadmap_is_not_found_not_empty(call):
    # ST015 joined on 14 Dec and has no roadmap. An empty goal list would read as "nothing left to do".
    r = call("get_roadmap", "P015", "parent", student_id="ST015")
    assert error_code(r) == "not_found"
    assert "no roadmap yet" in r["error"]["message"]


def test_milestone_contradicted_by_newer_progress_log_is_disputed(call):
    # Roadmap (updated 1 Dec) says ST002's prototype is done; L057 on 18 Dec says it is still pending.
    goals = call("get_roadmap", "P002", "parent", student_id="ST002")["data"]["goals"]
    m = next(m for g in goals for m in g["milestones"] if m["milestone_id"] == "ST002-G1-M2")
    assert m["status"] == "disputed"
    assert "still pending" in m["status_note"]
    # Other milestones are untouched.
    other = next(m for g in goals for m in g["milestones"] if m["milestone_id"] == "ST002-G1-M1")
    assert other["status"] == "done" and "status_note" not in other


# ---- students -------------------------------------------------------------

def test_messy_name_is_cleaned_and_searchable(call):
    r = call("list_students", "C02", "coach", name="khanna")
    assert r["data"]["students"] == [{"student_id": "ST011", "name": "Aarav Khanna", "grade": 11,
                                      "coach_id": "C02", "status": "active"}]


def test_name_filter_returns_every_match_rather_than_picking_one(call):
    # Two Aaravs on C02's roster: return both and let the model ask which one.
    r = call("list_students", "C02", "coach", name="aarav")
    assert ids(r["data"]["students"], "student_id") == ["ST003", "ST011"]


def test_paused_student_status_is_visible(call):
    assert call("list_students", "P013", "parent")["data"]["students"][0]["status"] == "paused"


def test_parent_with_two_children_must_say_which(call):
    r = call("get_roadmap", "P004", "parent")
    assert error_code(r) == "needs_clarification"
    assert "ST005" in r["error"]["message"] and "ST006" in r["error"]["message"]


def test_single_child_parent_and_teen_default_to_their_student(call):
    assert call("get_roadmap", "P001", "parent")["data"]["student_id"] == "ST001"
    assert call("list_sessions", "ST009", "teen")["data"]["sessions"][0]["student_id"] == "ST009"


def test_coach_must_name_the_student(call):
    assert error_code(call("list_sessions", "C01", "coach")) == "needs_clarification"


# ---- FAQs -----------------------------------------------------------------

def faq_ids(call, query, caller="P001", role="parent"):
    return ids(call("search_faqs", caller, role, query=query)["data"]["results"], "faq_id")


def test_only_the_newest_answer_of_a_duplicated_faq_is_returned(call):
    # F002 (24h notice, 2 a month, 2025) is superseded by F017 (12h, 3 a month, Sept 2026).
    assert faq_ids(call, "how do I reschedule a session")[0] == "F017"
    assert "F002" not in faq_ids(call, "reschedule")
    # F003 (30-day full refund, 2025) is superseded by F018 (14-day pro-rata).
    assert faq_ids(call, "what is the refund policy")[0] == "F018"
    assert "F003" not in faq_ids(call, "refund")


def test_faq_paraphrases_find_the_right_entry(call):
    assert faq_ids(call, "can I get my money back")[0] == "F018"
    assert faq_ids(call, "are there sessions during the christmas holidays")[0] == "F016"
    assert faq_ids(call, "can we move a session")[0] == "F017"
    assert faq_ids(call, "is my child's data safe")[0] == "F019"
    assert faq_ids(call, "what payment options are there")[0] == "F014"


def test_faq_that_does_not_exist_returns_nothing_not_a_guess(call):
    for q in ["is there a hostel", "what is the weather today", "do you offer coding classes"]:
        assert faq_ids(call, q) == [], q


def test_empty_query_is_invalid(call):
    assert error_code(call("search_faqs", "P001", "parent", query="   ")) == "invalid_request"
