"""Loads data/ once, cleans it, and holds the live state plus the action log.

Every quirk of the dataset is handled here, so the tools only ever see clean records.
Anything we had to fix or flag is recorded in `Store.data_issues` (and in the README).
"""
import json
import os
import re
import threading
from datetime import date, datetime
from pathlib import Path

from . import clock

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ALCOVIA_DATA_DIR", ROOT / "data"))
LOG_PATH = Path(os.environ.get("ALCOVIA_ACTIONS_LOG", ROOT / "actions_log.jsonl"))

# Words in a progress log that mean a milestone is not finished.
_NOT_DONE_WORDS = re.compile(r"\b(pending|not submitted|not done|not finished|not complete)", re.I)
_QUOTED = re.compile(r"'([^']+)'|\"([^\"]+)\"")


def _clean_name(name: str) -> str:
    name = " ".join(name.split())
    return name.title() if name == name.lower() else name


def _blank_to_none(value):
    return value if isinstance(value, str) and value.strip() else None


def _question_key(question: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", question.lower()).strip()


class Store:
    def __init__(self, data_dir: Path = DATA_DIR, log_path: Path = LOG_PATH):
        self.data_dir = data_dir
        self.log_path = log_path
        self.lock = threading.RLock()
        self._load()
        self._replay_log()

    # ---------- lifecycle ----------

    def _read(self, name: str):
        with open(self.data_dir / name, encoding="utf-8") as f:
            return json.load(f)

    def reset(self) -> None:
        with self.lock:
            self.log_path.write_text("", encoding="utf-8")
            self._load()

    def _load(self) -> None:
        self.data_issues: list[str] = []
        self.actions: list[dict] = []

        meta = self._read("meta.json")
        self.now: datetime = clock.parse_timestamp(meta["now"])
        self.timezone_name: str = meta.get("timezone", "Asia/Kolkata")

        self.students = {}
        for s in self._read("students.json"):
            sid = s["student_id"].strip().upper()
            cleaned = _clean_name(s["name"])
            if cleaned != s["name"]:
                self.data_issues.append(f"{sid}: name {s['name']!r} normalised to {cleaned!r}")
            self.students[sid] = {**s, "student_id": sid, "name": cleaned}

        self.parents = {p["parent_id"]: p for p in self._read("parents.json")}
        self.coaches = {c["coach_id"]: c for c in self._read("coaches.json")}
        self.roadmaps = {r["student_id"].strip().upper(): r for r in self._read("roadmaps.json")}
        for sid in self.students:
            if sid not in self.roadmaps:
                self.data_issues.append(f"{sid}: has no roadmap yet")

        self._load_sessions()
        self._load_progress()
        self._load_faqs()
        self._find_milestone_conflicts()

    def _load_sessions(self) -> None:
        self.sessions: dict[str, dict] = {}
        for raw in self._read("sessions.json"):
            sid = raw["session_id"].strip().upper()
            if sid in self.sessions:
                same = self.sessions[sid]["_raw"] == raw
                self.data_issues.append(
                    f"{sid}: listed twice ({'identical, kept one' if same else 'conflicting, kept the first'})"
                )
                continue
            start = clock.parse_timestamp(raw["start"])
            if not clock.has_offset(raw["start"]) or raw["start"].endswith("Z"):
                self.data_issues.append(f"{sid}: start {raw['start']!r} is not in IST, converted")
            self.sessions[sid] = {
                "_raw": raw,
                "session_id": sid,
                "student_id": raw["student_id"].strip().upper(),
                "mentor_id": raw.get("mentor_id"),
                "mentor_name": raw.get("mentor_name"),
                "type": raw.get("type"),
                "start": start,
                "duration_min": int(raw.get("duration_min") or 45),
                "status": raw.get("status"),
                "summary": _blank_to_none(raw.get("summary_for_family")),
                # internal_note is deliberately not copied: no tool may ever return it.
            }

    def _load_progress(self) -> None:
        self.progress: list[dict] = []
        for raw in self._read("progress_logs.json"):
            sid = raw["student_id"].strip().upper()
            if sid != raw["student_id"]:
                self.data_issues.append(f"{raw['log_id']}: student_id {raw['student_id']!r} normalised to {sid}")
            d = clock.parse_data_date(raw["date"])
            if d.isoformat() != raw["date"]:
                self.data_issues.append(f"{raw['log_id']}: date {raw['date']!r} read as DD/MM/YYYY -> {d}")
            self.progress.append({"log_id": raw["log_id"], "student_id": sid, "date": d, "text": raw["text"]})
        self.progress.sort(key=lambda e: (e["date"], e["log_id"]))

    def _load_faqs(self) -> None:
        faqs = self._read("faqs.json")
        latest: dict[str, dict] = {}
        for f in faqs:
            key = _question_key(f["question"])
            if key not in latest or f["updated_at"] > latest[key]["updated_at"]:
                latest[key] = f
        self.faqs = []
        for f in faqs:
            current = latest[_question_key(f["question"])]
            if current is not f:
                self.data_issues.append(f"{f['faq_id']}: superseded by {current['faq_id']} (newer answer)")
                continue
            self.faqs.append(f)

    def _find_milestone_conflicts(self) -> None:
        """A progress log newer than the roadmap that says a 'done' milestone is still pending."""
        self.milestone_conflicts: dict[str, dict] = {}
        for entry in self.progress:
            roadmap = self.roadmaps.get(entry["student_id"])
            if not roadmap or entry["date"] <= clock.parse_data_date(roadmap["updated_at"]):
                continue
            if not _NOT_DONE_WORDS.search(entry["text"]):
                continue
            quoted = {(a or b).strip().lower() for a, b in _QUOTED.findall(entry["text"])}
            for goal in roadmap["goals"]:
                for m in goal["milestones"]:
                    if m["status"] == "done" and m["title"].strip().lower() in quoted:
                        self.milestone_conflicts[m["milestone_id"]] = entry
                        self.data_issues.append(
                            f"{m['milestone_id']}: roadmap says done, but {entry['log_id']} "
                            f"({entry['date']}) says it is still pending"
                        )

    # ---------- action log ----------

    def _replay_log(self) -> None:
        """Rebuild state from actions_log.jsonl so a restart does not lose rescheduled sessions."""
        if not self.log_path.exists():
            return
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            self.actions.append(entry)
            if entry["tool"] == "reschedule_session":
                s = self.sessions.get(entry["result"]["session"]["session_id"])
                if s:
                    s["start"] = clock.parse_timestamp(entry["result"]["session"]["start"])

    def append_action(self, entry: dict) -> None:
        entry = {"logged_at": clock.to_ist_string(self.now), **entry}
        self.actions.append(entry)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def actions_of(self, tool: str) -> list[dict]:
        return [a for a in self.actions if a["tool"] == tool]

    def next_id(self, tool: str, prefix: str) -> str:
        return f"{prefix}-{len(self.actions_of(tool)) + 1:04d}"

    # ---------- queries used by several tools ----------

    def sessions_for(self, student_id: str) -> list[dict]:
        found = [s for s in self.sessions.values() if s["student_id"] == student_id]
        return sorted(found, key=lambda s: (s["start"], s["session_id"]))

    def today(self) -> date:
        return self.now.astimezone(clock.IST).date()
