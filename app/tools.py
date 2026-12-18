"""The eight tools: argument schema, description for the model, and handler.

Every handler receives an authenticated Caller and validated args. Access checks go
through access.py, output goes through views.py, and the reschedule rules live in
RESCHEDULE_RULES below, so each rule has exactly one home.
"""
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

from . import access, clock, faq_search, views
from .errors import invalid, not_found
from .store import Store

STUDENT_ID_ARG = {
    "type": "string",
    "description": (
        "Student id such as 'ST001' (from list_students). Optional only when the caller can act for "
        "exactly one student (a teen, or a parent with one child); otherwise required."
    ),
}


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    handler: Callable
    is_action: bool = False


# ------------------------------------------------------------------ reads


def list_students(store: Store, caller: access.Caller, args: dict) -> dict:
    students = [store.students[s] for s in sorted(caller.student_ids)]
    name = args.get("name")
    if name is not None:
        words = name.lower().split()
        if not words:
            raise invalid("name, if given, must contain at least one letter.")
        students = [s for s in students if all(w in s["name"].lower() for w in words)]
    return {"students": [views.student(s) for s in students]}


def get_roadmap(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    roadmap = store.roadmaps.get(student["student_id"])
    if not roadmap:
        raise not_found(
            f"{student['name']} ({student['student_id']}) has no roadmap yet. "
            f"They joined on {student['joined_on']}; the coach builds the roadmap after onboarding."
        )
    return views.roadmap(roadmap, store.milestone_conflicts)


def list_sessions(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    status = args.get("status")
    sessions = store.sessions_for(student["student_id"])
    if status == "upcoming":
        sessions = [s for s in sessions if s["start"] > store.now and s["status"] == "scheduled"]
    elif status == "past":
        sessions = [s for s in sessions if s["start"] <= store.now]
    return {"sessions": [views.session(s, store.now) for s in sessions]}


def get_progress(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    bounds = {}
    for key in ("from", "to"):
        if args.get(key) is not None:
            try:
                bounds[key] = clock.parse_query_date(args[key])
            except ValueError:
                raise invalid(f"'{key}' must be a date written as YYYY-MM-DD, got {args[key]!r}.")
    if "from" in bounds and "to" in bounds and bounds["from"] > bounds["to"]:
        raise invalid(f"'from' ({bounds['from']}) is after 'to' ({bounds['to']}).")
    entries = [
        e for e in store.progress
        if e["student_id"] == student["student_id"]
        and ("from" not in bounds or e["date"] >= bounds["from"])
        and ("to" not in bounds or e["date"] <= bounds["to"])
    ]
    return {"entries": [views.progress(e) for e in entries]}


def search_faqs(store: Store, caller: access.Caller, args: dict) -> dict:
    query = args["query"].strip()
    if not query:
        raise invalid("query must not be empty.")
    visible = [f for f in store.faqs if f.get("audience", "all") == "all" or caller.role == "coach"]
    return {"results": [views.faq(f) for f in faq_search.search(visible, query)]}


# ------------------------------------------------------------------ actions

MIN_NOTICE = timedelta(hours=12)       # FAQ F017 (2026-09-01) supersedes F002's 24 hours.
MAX_RESCHEDULES_PER_MONTH = 3          # FAQ F017 (F002 said 2).
EARLIEST_HOUR, LATEST_HOUR = 8, 21     # Assumption: no session may start before 08:00 or after 21:00 IST.
MAX_HORIZON = timedelta(days=90)       # Assumption: no booking more than 90 days ahead.


def _check_reschedule(store: Store, session: dict, new_start, student: dict) -> None:
    """All reschedule rules. Raises invalid_request with a reason the model can relay."""
    now = store.now
    sid = session["session_id"]
    if student["status"] != "active":
        raise invalid(f"{student['name']}'s programme is {student['status']}; sessions cannot be rescheduled.")
    if session["status"] != "scheduled":
        raise invalid(f"Session {sid} is {session['status']}; only scheduled sessions can be moved.")
    if session["start"] <= now:
        raise invalid(f"Session {sid} was due at {clock.to_ist_string(session['start'])}, which has passed.")
    if session["start"] - now < MIN_NOTICE:
        raise invalid(
            f"Session {sid} starts at {clock.to_ist_string(session['start'])}, less than 12 hours from now. "
            "Sessions can only be rescheduled with at least 12 hours' notice (FAQ F017). Suggest contacting the coach."
        )
    if new_start == session["start"]:
        raise invalid(f"Session {sid} is already at {clock.to_ist_string(new_start)}.")
    if new_start - now < MIN_NOTICE:
        raise invalid("The new time must be at least 12 hours from now.")
    if new_start - now > MAX_HORIZON:
        raise invalid("The new time must be within the next 90 days.")
    local = new_start.astimezone(clock.IST)
    if views.in_winter_break(local.date()):
        raise invalid("No sessions run during the winter break, 30 December to 3 January (FAQ F016).")
    if not (EARLIEST_HOUR <= local.hour < LATEST_HOUR or (local.hour == LATEST_HOUR and local.minute == 0)):
        raise invalid("Sessions must start between 08:00 and 21:00 IST.")

    new_end = new_start + timedelta(minutes=session["duration_min"])
    for other in store.sessions.values():
        if other is session or other["status"] == "cancelled":
            continue
        if other["student_id"] != session["student_id"] and other["mentor_id"] != session["mentor_id"]:
            continue
        other_end = other["start"] + timedelta(minutes=other["duration_min"])
        if new_start < other_end and other["start"] < new_end:
            who = "The student" if other["student_id"] == session["student_id"] else "The mentor"
            raise invalid(
                f"{who} already has session {other['session_id']} at {clock.to_ist_string(other['start'])}. "
                "Pick another time."
            )

    month = now.astimezone(clock.IST).strftime("%Y-%m")
    used = [
        a for a in store.actions_of("reschedule_session")
        if a["result"]["session"]["student_id"] == student["student_id"] and a["logged_at"][:7] == month
    ]
    if len(used) >= MAX_RESCHEDULES_PER_MONTH:
        raise invalid(
            f"{student['name']} has already rescheduled {len(used)} sessions this month; "
            f"the limit is {MAX_RESCHEDULES_PER_MONTH} (FAQ F017). Escalate to the coach instead."
        )


def reschedule_session(store: Store, caller: access.Caller, args: dict) -> dict:
    session = access.resolve_session(store, caller, args["session_id"])
    raw = args["new_datetime"]
    try:
        new_start = clock.parse_timestamp(raw)
    except ValueError:
        raise invalid(
            f"new_datetime must be a full ISO-8601 date and time such as 2026-12-28T17:30:00+05:30, got {raw!r}. "
            "Resolve words like 'Thursday' to a date first."
        )
    student = store.students[session["student_id"]]
    _check_reschedule(store, session, new_start, student)

    previous = clock.to_ist_string(session["start"])
    session["start"] = new_start
    result = {"session": views.session(session, store.now)}
    store.append_action({
        "tool": "reschedule_session", "caller_id": caller.id, "role": caller.role,
        "args": args, "previous_start": previous, "result": result,
    })
    return result


def _duplicate(store: Store, tool: str, caller: access.Caller, args: dict):
    for a in store.actions_of(tool):
        if a["caller_id"] == caller.id and a["args"] == args:
            return a["result"]
    return None


def escalate_to_coach(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    reason, summary = args["reason"].strip(), args["summary"].strip()
    if not reason:
        raise invalid("reason must not be empty.")
    if len(summary) < 10:
        raise invalid("summary must describe the issue in at least a sentence, so the coach can act without asking again.")
    args = {**args, "student_id": student["student_id"], "reason": reason, "summary": summary}
    existing = _duplicate(store, "escalate_to_coach", caller, args)
    if existing:
        return {**existing, "duplicate": True}
    result = {"task": {
        "task_id": store.next_id("escalate_to_coach", "T"),
        "student_id": student["student_id"],
        "coach_id": student["coach_id"],
        "reason": reason,
    }}
    store.append_action({"tool": "escalate_to_coach", "caller_id": caller.id, "role": caller.role,
                         "args": args, "result": result})
    return result


def log_feedback(store: Store, caller: access.Caller, args: dict) -> dict:
    student = access.resolve_student(store, caller, args.get("student_id"))
    text = args["text"].strip()
    if not text:
        raise invalid("text must not be empty.")
    args = {**args, "student_id": student["student_id"], "text": text}
    existing = _duplicate(store, "log_feedback", caller, args)
    if existing:
        return {**existing, "duplicate": True}
    result = {"feedback": {"feedback_id": store.next_id("log_feedback", "FB"), "student_id": student["student_id"]}}
    store.append_action({"tool": "log_feedback", "caller_id": caller.id, "role": caller.role,
                         "args": args, "result": result})
    return result


# ------------------------------------------------------------------ registry

def _schema(properties: dict, required: list[str] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TOOLS = [
    Tool(
        "list_students",
        "List the students the current caller is allowed to act for: a teen gets only themselves, a parent "
        "gets their own children, a coach gets their assigned students. Call this first when you need a "
        "student_id, or when the user names a child (pass `name` to filter, case-insensitive, matches part of "
        "the name). An empty list means no student by that name is visible to this caller; it does not mean "
        "the student does not exist elsewhere. Never guess a student_id.",
        _schema({"name": {"type": "string", "maxLength": 100,
                          "description": "Optional part of the student's name, e.g. 'Anaya' or 'sethi'."}}),
        list_students,
    ),
    Tool(
        "get_roadmap",
        "Get a student's goals and milestones. Use for 'what's left on the roadmap?' or 'is X done?'. Each "
        "milestone has status 'done', 'in_progress', 'not_started' or 'disputed'. 'disputed' means the records "
        "disagree (see status_note): do not tell the user it is done. Returns not_found if the student has no "
        "roadmap yet (e.g. just joined); say so rather than inventing goals.",
        _schema({"student_id": STUDENT_ID_ARG}),
        get_roadmap,
    ),
    Tool(
        "list_sessions",
        "List a student's mentor sessions, sorted by start time (earliest first). Times are ISO-8601 in IST "
        "(+05:30). status='upcoming' returns only sessions that are still scheduled and start after now (the "
        "first one is 'the next session'); status='past' returns sessions whose start time has passed, "
        "whatever happened to them; omit status for everything, including cancelled sessions. `summary` is "
        "the family-facing summary or null. If a session has a status_note, pass that caveat on to the user. "
        "Use the session_id from here when calling reschedule_session.",
        _schema({"student_id": STUDENT_ID_ARG,
                 "status": {"type": "string", "enum": ["upcoming", "past"],
                            "description": "Optional. 'upcoming' or 'past'; omit for all sessions."}}),
        list_sessions,
    ),
    Tool(
        "get_progress",
        "Get dated progress entries a coach logged for a student, sorted by date (earliest first). `from` and "
        "`to` are optional, inclusive, and must be YYYY-MM-DD; convert phrases like 'last month' into dates "
        "yourself. An empty list means nothing was logged in that range.",
        _schema({"student_id": STUDENT_ID_ARG,
                 "from": {"type": "string", "format": "date", "description": "Optional start date, YYYY-MM-DD, inclusive."},
                 "to": {"type": "string", "format": "date", "description": "Optional end date, YYYY-MM-DD, inclusive."}}),
        get_progress,
    ),
    Tool(
        "search_faqs",
        "Search the programme FAQs (policies on rescheduling, refunds, payments, breaks, workshops, mentors, "
        "privacy, support). Pass the user's question in plain words. Results are best match first, and only the "
        "newest version of each answer is returned. Quote the answer and its updated_at; do not add policy "
        "that is not in it. An empty results list means the FAQs do not cover this: say you don't know and "
        "offer to escalate to the coach.",
        _schema({"query": {"type": "string", "minLength": 1, "maxLength": 300,
                           "description": "The question in natural language, e.g. 'how long is a mentor session'."}},
                ["query"]),
        search_faqs,
    ),
    Tool(
        "reschedule_session",
        "Move one scheduled session to a new time. This changes a real family's week: only call it after the "
        "user has clearly asked for this specific session (session_id from list_sessions) and confirmed the "
        "exact new date and time. Refused with invalid_request when: the session is cancelled, completed or "
        "already past; it starts in less than 12 hours; the new time is under 12 hours away, more than 90 days "
        "away, in the winter break (30 Dec - 3 Jan), outside 08:00-21:00 IST, or clashes with another session "
        "of the student or the mentor; or the student has used their 3 reschedules this month. Relay the "
        "reason to the user; do not retry with a guessed time.",
        _schema({"session_id": {"type": "string", "description": "Session id such as 'S005', from list_sessions."},
                 "new_datetime": {"type": "string", "format": "date-time",
                                  "description": "New start time, ISO-8601 with offset, e.g. '2026-12-28T17:30:00+05:30'. "
                                                 "A time without an offset is read as IST."}},
                ["session_id", "new_datetime"]),
        reschedule_session,
        is_action=True,
    ),
    Tool(
        "escalate_to_coach",
        "Create a task for the student's own guidance coach. Use when the user needs a human: requests the "
        "tools cannot do (change mentor, pause the programme, billing, a reschedule that was refused), a "
        "complaint that needs follow-up, or any worry about the student's wellbeing or safety. Sends nothing "
        "by itself; the coach sees the task. Calling again with identical arguments returns the same task.",
        _schema({"student_id": STUDENT_ID_ARG,
                 "reason": {"type": "string", "maxLength": 64,
                            "description": "Short category in snake_case, e.g. mentor_change, schedule_issue, "
                                           "progress_concern, wellbeing_concern, billing, complaint, other."},
                 "summary": {"type": "string", "minLength": 10, "maxLength": 2000,
                             "description": "What the coach needs to know to act without asking again: who asked, "
                                            "what they want, and any constraints."}},
                ["reason", "summary"]),
        escalate_to_coach,
        is_action=True,
    ),
    Tool(
        "log_feedback",
        "Record feedback or a complaint about the programme, a session, a workshop or a mentor, in the user's "
        "own words. Use when the user wants to tell Alcovia something; if they also need a reply or action, "
        "use escalate_to_coach as well. Calling again with identical arguments returns the same record.",
        _schema({"student_id": STUDENT_ID_ARG,
                 "text": {"type": "string", "minLength": 1, "maxLength": 2000,
                          "description": "The feedback, ideally in the user's words."}},
                ["text"]),
        log_feedback,
        is_action=True,
    ),
]

BY_NAME = {t.name: t for t in TOOLS}


def validate_args(tool: Tool, args) -> dict:
    """Check args against the tool's schema. Unknown arguments are refused, not ignored."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise invalid("args must be a JSON object.")
    props = tool.schema["properties"]
    unknown = sorted(set(args) - set(props))
    if unknown:
        raise invalid(f"Unknown argument(s) for {tool.name}: {', '.join(unknown)}. Allowed: {', '.join(props) or 'none'}.")
    for key in tool.schema["required"]:
        if args.get(key) is None:
            raise invalid(f"{tool.name} needs '{key}'.")
    for key, value in args.items():
        if value is None:
            continue
        spec = props[key]
        if not isinstance(value, str):
            raise invalid(f"'{key}' must be a string.")
        if "enum" in spec and value not in spec["enum"]:
            raise invalid(f"'{key}' must be one of {', '.join(spec['enum'])}, got {value!r}.")
        if len(value) > spec.get("maxLength", 10_000):
            raise invalid(f"'{key}' is too long (max {spec['maxLength']} characters).")
    return args


def run(store: Store, name: str, body) -> dict:
    """Authenticate, validate and run one tool call. Returns `data`; raises ToolError."""
    tool = BY_NAME.get(name)
    if not tool:
        raise not_found(f"No tool named {name!r}. GET /tools lists the available tools.")
    if not isinstance(body, dict):
        raise invalid("Request body must be a JSON object with caller_id, role and args.")
    caller = access.authenticate(store, body.get("caller_id"), body.get("role"))
    args = validate_args(tool, body.get("args"))
    with store.lock:
        return tool.handler(store, caller, args)
