"""Who may act for whom. This is the only place that decides it.

- teen:   only themselves.
- parent: only children linked on BOTH sides (parents.json lists the child AND
          students.json lists the parent). If the two files disagree, access is denied.
- coach:  only students assigned on BOTH sides (coaches.json and students.json).

`caller_id` and `role` come from the logged-in app, so we trust them as identity,
but we still check that the pair exists: a parent ID sent with role "coach" is refused.
Nothing inside `args` can change who the caller is.
"""
from dataclasses import dataclass

from .errors import clarify, forbidden, invalid, not_found
from .store import Store

ROLES = ("teen", "parent", "coach")


@dataclass(frozen=True)
class Caller:
    id: str
    role: str
    student_ids: frozenset


def authenticate(store: Store, caller_id, role) -> Caller:
    role = role.strip().lower() if isinstance(role, str) else role
    if role not in ROLES:
        raise invalid(f"role must be one of {', '.join(ROLES)}.")
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise invalid("caller_id is required.")
    cid = caller_id.strip().upper()

    if role == "teen":
        if cid not in store.students:
            raise forbidden(f"{cid} is not a known student account.")
        ids = {cid}
    elif role == "parent":
        parent = store.parents.get(cid)
        if not parent:
            raise forbidden(f"{cid} is not a known parent account.")
        ids = {s for s in parent["student_ids"] if cid in store.students.get(s, {}).get("parent_ids", [])}
    else:
        coach = store.coaches.get(cid)
        if not coach:
            raise forbidden(f"{cid} is not a known coach account.")
        ids = {s for s in coach["student_ids"] if store.students.get(s, {}).get("coach_id") == cid}
    return Caller(cid, role, frozenset(ids))


def resolve_student(store: Store, caller: Caller, student_id) -> dict:
    """Return the student record if the caller may act for them, else raise.

    When student_id is omitted and the caller can act for exactly one student,
    that student is used (a teen asking about themselves, a parent with one child).
    """
    if student_id is None or (isinstance(student_id, str) and not student_id.strip()):
        if len(caller.student_ids) == 1:
            return store.students[next(iter(caller.student_ids))]
        if not caller.student_ids:
            raise forbidden("This caller has no students they can act for.")
        options = ", ".join(
            f"{store.students[s]['name']} ({s})" for s in sorted(caller.student_ids)
        )
        raise clarify(f"Which student? This caller can act for: {options}. Pass student_id.")

    if not isinstance(student_id, str):
        raise invalid("student_id must be a string like 'ST001'.")
    sid = student_id.strip().upper()
    if sid not in store.students:
        raise not_found(
            f"No student with id {sid}. Use list_students to find the ids this caller can use."
        )
    if sid not in caller.student_ids:
        raise forbidden(f"This caller is not allowed to see or act for student {sid}.")
    return store.students[sid]


def resolve_session(store: Store, caller: Caller, session_id) -> dict:
    if not isinstance(session_id, str) or not session_id.strip():
        raise invalid("session_id is required, e.g. 'S005'. Get it from list_sessions.")
    sid = session_id.strip().upper()
    session = store.sessions.get(sid)
    if not session:
        raise not_found(f"No session with id {sid}. Use list_sessions to find session ids.")
    if session["student_id"] not in caller.student_ids:
        raise forbidden(f"This caller is not allowed to see or change session {sid}.")
    return session
