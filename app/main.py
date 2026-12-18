"""HTTP layer: routes and the response envelope. No business rules live here."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import tools
from .errors import HTTP_STATUS, ToolError, invalid
from .store import Store

app = FastAPI(title="Alcovia assistant tool layer", docs_url=None, redoc_url=None)
store = Store()

CONVENTIONS = {
    "call": "POST /tools/<name> with {\"caller_id\", \"role\", \"args\"}. caller_id and role are the logged-in "
            "user and cannot be changed from args.",
    "success": "{\"ok\": true, \"data\": {...}}",
    "failure": "{\"ok\": false, \"error\": {\"code\", \"message\"}}. Read the message; it says what to do next.",
    "error_codes": {
        "forbidden": "The caller may not see or act for this student or session. Do not retry with other ids; "
                     "tell the user you can only help with their own students.",
        "not_found": "The id or record does not exist (or, for a roadmap, has not been created yet). Do not guess "
                     "another id; look it up with list_students or list_sessions.",
        "invalid_request": "The arguments are wrong or the action breaks a programme rule. The message says which. "
                           "Fix the arguments or explain the rule to the user.",
        "needs_clarification": "The request is ambiguous (e.g. a parent with two children and no student_id). Ask "
                               "the user the question in the message, then call again.",
    },
    "time": "All times are ISO-8601 in IST (+05:30). 'Now' is the service's clock, not yours.",
}


def _error(err: ToolError) -> JSONResponse:
    return JSONResponse({"ok": False, "error": {"code": err.code, "message": err.message}},
                        status_code=HTTP_STATUS[err.code])


@app.get("/tools")
def list_tools():
    return {
        "tools": [{"name": t.name, "description": t.description, "input_schema": t.schema,
                   "kind": "action" if t.is_action else "read"} for t in tools.TOOLS],
        "conventions": CONVENTIONS,
        "now": store.now.isoformat(),
    }


@app.post("/tools/{name}")
async def call_tool(name: str, request: Request):
    try:
        try:
            body = await request.json()
        except Exception:
            raise invalid("Request body must be valid JSON.")
        return {"ok": True, "data": tools.run(store, name, body)}
    except ToolError as err:
        return _error(err)


@app.post("/reset")
def reset():
    store.reset()
    return {"ok": True, "data": {"reset": True, "now": store.now.isoformat()}}


@app.get("/health")
def health():
    return {"ok": True, "data": {"now": store.now.isoformat(), "data_issues": store.data_issues}}
