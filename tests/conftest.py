import os
import tempfile

import pytest

# Point the action log at a temp file before the app is imported, so tests never touch the real one.
_TMP = tempfile.mkdtemp(prefix="alcovia-tests-")
os.environ["ALCOVIA_ACTIONS_LOG"] = os.path.join(_TMP, "actions_log.jsonl")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app, store  # noqa: E402


@pytest.fixture
def client():
    c = TestClient(app)
    assert c.post("/reset").json()["ok"]
    return c


@pytest.fixture
def call(client):
    """call("list_sessions", "P007", "parent", student_id="ST008") -> parsed JSON body."""
    def _call(tool, caller_id, role, **args):
        return client.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args}).json()
    return _call


@pytest.fixture
def log_lines():
    def _lines():
        with open(store.log_path, encoding="utf-8") as f:
            return [line for line in f if line.strip()]
    return _lines


def error_code(resp):
    assert resp["ok"] is False, resp
    return resp["error"]["code"]
