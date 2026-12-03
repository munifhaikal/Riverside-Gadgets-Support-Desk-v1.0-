"""Shared paths, environment loading, Malaysia timezone helpers, and JSON storage I/O."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(__file__).resolve().parent / "data"
MYT = timezone(timedelta(hours=8))

load_dotenv(PROJECT_ROOT / ".env", override=True)


def data_path(filename: str) -> Path:
    """Return path to a data file inside DATA_DIR (supports test directory overrides)."""
    return DATA_DIR / filename


def read_json(filename: str, default):
    """Read a JSON file from DATA_DIR, returning default if missing or empty."""
    path = data_path(filename)
    if not path.exists():
        return default
    raw = path.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else default


def write_json(filename: str, payload) -> None:
    """Write formatted JSON atomically to DATA_DIR."""
    path = data_path(filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def myt_date_from_iso(ts: str | datetime | None) -> date | None:
    """Convert an ISO-8601 timestamp string or datetime to a MYT (UTC+8) calendar date."""
    if not ts:
        return None
    if isinstance(ts, datetime):
        dt = ts
    else:
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(MYT).date()
