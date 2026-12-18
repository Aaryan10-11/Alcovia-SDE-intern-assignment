"""Time handling. "Now" comes from data/meta.json, never from the system clock.

All timestamps leave the service in IST (+05:30), the programme's timezone, so the
model never has to compare a 'Z' time with a '+05:30' time itself.
"""
import re
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))  # Asia/Kolkata has no DST, a fixed offset is exact.

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY_DATE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_HAS_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_HAS_OFFSET = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 date-time. A value without an offset is read as IST.

    Raises ValueError for anything that is not a full date and time.
    """
    if not isinstance(value, str) or not _HAS_TIME.match(value.strip()):
        raise ValueError("expected an ISO-8601 date and time, e.g. 2026-12-28T17:30:00+05:30")
    text = value.strip()
    dt = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt


def has_offset(value: str) -> bool:
    return bool(_HAS_OFFSET.search(value.strip()))


def to_ist_string(dt: datetime) -> str:
    return dt.astimezone(IST).isoformat()


def parse_query_date(value: str) -> date:
    """Strict YYYY-MM-DD, used for arguments that come from the model."""
    if not isinstance(value, str) or not _ISO_DATE.match(value.strip()):
        raise ValueError("expected a date as YYYY-MM-DD")
    return date.fromisoformat(value.strip())


def parse_data_date(value: str) -> date:
    """Lenient parse for dates found in the dataset: YYYY-MM-DD or DD/MM/YYYY (Indian order)."""
    text = value.strip()
    if _ISO_DATE.match(text):
        return date.fromisoformat(text)
    m = _DMY_DATE.match(text)
    if m:
        day, month, year = (int(g) for g in m.groups())
        return date(year, month, day)
    raise ValueError(f"unrecognised date {value!r}")
