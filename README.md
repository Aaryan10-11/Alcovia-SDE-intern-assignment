# Alcovia take-home: the tool layer

The eight assistant tools as an HTTP service (Python, FastAPI). Brief: [ASSIGNMENT.md](ASSIGNMENT.md).

```bash
pip install -r requirements.txt
python -m app        # starts the service on http://127.0.0.1:8000 (set PORT to change)
python -m pytest     # the tests; no running server needed
```

Endpoints: `POST /tools/<name>`, `GET /tools`, `POST /reset`, and `GET /health`, which lists the data issues found at load. A `Dockerfile` and `render.yaml` are included for hosting.

## Design: each rule has one home

`access.py`: who may act for whom (the only privacy check). `views.py`: the only fields that may leave. `tools.py`: schemas, validation and reschedule rules. `store.py`: data cleaning, state, action log. `clock.py`: "now" from `meta.json`, IST output.

## What I found in the data

- **Unsafe notes:** S010's `internal_note` holds a prompt injection; S012's says not to share with family. No tool returns internal notes, phones or emails to anyone, coaches included.
- **Times:** S007 and S008 are stored in UTC. S007 is 11:30 IST today, so it is upcoming. S006 is past but still "scheduled": listed as past, with a `status_note`.
- **Contradiction:** ST002's roadmap says the prototype is done; a newer log says it is pending. Returned as `disputed`, never as done.
- **FAQs:** F017 replaces F002 and F018 replaces F003; only the newest is returned. F020 and F021 are internal, so coaches only.
- **Gaps:** ST015 has no roadmap yet, so `not_found` says why. S068 is booked inside the winter break and is flagged.
- **Formatting:** S057 is duplicated, ST011's name is untidy, L010's ID is lowercase, and some log dates are DD/MM/YYYY. All are cleaned at load.

## Decisions and assumptions

- **Errors:** `forbidden` = not your student, or an identity we don't know. `not_found` = no such record. `invalid_request` = bad arguments or a broken programme rule. `needs_clarification` = ambiguous, e.g. a parent of two gives no `student_id`; a caller with exactly one student gets that one. HTTP status is 403/404/400/422.
- **Unknown arguments are refused,** so a model learns its filter did nothing.
- **Rescheduling** follows F017 and F016: 12 hours' notice, 3 a month, nothing from 30 Dec to 3 Jan. The session must be scheduled, the student active, and neither student nor mentor double-booked. *My assumptions, not in the data:* starts between 08:00 and 21:00 IST, at most 90 days ahead, a time without an offset is IST, and the new time also needs 12 hours' notice. The monthly count covers only moves made through this service.
- **Repeated actions:** an identical escalation or feedback returns the first record with `duplicate: true` and is not logged twice, so a retrying model cannot spam a coach. Repeating a reschedule is refused, because the session is already at that time.
- **FAQ search** is keyword matching with a small synonym list. No good match returns an empty list, not the nearest guess.
- **State:** the log is replayed on restart; `POST /reset` clears it.
