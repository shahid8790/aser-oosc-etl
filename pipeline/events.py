"""Event source: simulated live field submissions (one event = one child record
sent from a surveyor's tablet). Shared by the generator (9_generate_events.py),
the streaming job (spark/10_stream_events.py) and the tests.

No personal data: household and surveyor references are random tokens.
"""
from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta, timezone

# Field name -> Spark SQL type. The streaming job reads JSON with exactly this schema.
EVENT_FIELDS = {
    "event_id": "STRING",
    "event_time": "STRING",          # ISO-8601 UTC
    "survey_year": "INT",
    "district": "STRING",
    "area": "STRING",                # Rural / Urban
    "household_ref": "STRING",
    "child_age": "INT",
    "child_gender": "STRING",        # M / F / U
    "enrollment_status": "STRING",   # enrolled / never_enrolled / dropped_out
    "reading_level": "INT",          # 1-5 or null (not tested)
    "surveyor_ref": "STRING",
    "app_version": "STRING",
}

# Quarantine rules, checked in this order; the first that matches is the reject reason.
# SQL over the parsed event + `district_key`/`known_district`/`is_duplicate` added by the job.
RULES = [
    ("malformed_json", "_corrupt_record IS NOT NULL"),
    ("missing_event_id", "event_id IS NULL OR trim(event_id) = ''"),
    ("duplicate_event", "is_duplicate"),
    ("bad_age", "child_age IS NULL OR child_age < 3 OR child_age > 16"),
    ("bad_gender", "child_gender IS NULL OR child_gender NOT IN ('M', 'F', 'U')"),
    ("bad_status", "enrollment_status IS NULL OR enrollment_status NOT IN ('enrolled', 'never_enrolled', 'dropped_out')"),
    ("bad_reading_level", "reading_level IS NOT NULL AND (reading_level < 1 OR reading_level > 5)"),
    ("unknown_district", "NOT known_district"),
    ("bad_event_time", "to_timestamp(event_time) IS NULL OR to_timestamp(event_time) > current_timestamp() + INTERVAL 1 HOUR"),
]

FALLBACK_DISTRICTS = ["LAHORE", "KARACHI WEST", "QUETTA", "PESHAWAR", "MUSAKHEL", "SHERANI",
                      "DERA BUGTI", "THARPARKAR", "GHOTKI", "MULTAN", "SWAT", "KOHISTAN"]


def make_event(rng: random.Random, districts: list[str], now: datetime, survey_year: int = 2026) -> dict:
    """A realistic, valid event."""
    age = rng.randint(3, 16)
    gender = rng.choices(["M", "F", "U"], weights=[56, 43, 1])[0]
    p_out = 0.22 if gender == "F" else 0.14
    status = rng.choices(["enrolled", "never_enrolled", "dropped_out"],
                         weights=[1 - p_out, p_out * 0.7, p_out * 0.3])[0]
    reading = None if rng.random() < 0.15 else min(5, max(1, int(rng.gauss(1 + (age - 3) * 0.35, 1))))
    return {
        "event_id": str(uuid.UUID(int=rng.getrandbits(128))),
        "event_time": (now - timedelta(seconds=rng.randint(0, 3600))).isoformat(timespec="seconds"),
        "survey_year": survey_year,
        "district": rng.choice(districts),
        "area": rng.choices(["Rural", "Urban"], weights=[85, 15])[0],
        "household_ref": f"H{rng.getrandbits(40):010x}",
        "child_age": age,
        "child_gender": gender,
        "enrollment_status": status,
        "reading_level": reading,
        "surveyor_ref": f"S{rng.randint(1, 400):04d}",
        "app_version": rng.choice(["3.1.0", "3.1.2"]),
    }


def corrupt(event: dict, rng: random.Random) -> str:
    """Turn a valid event into one realistic defect. Returns the JSON line to write."""
    kind = rng.choice(["age", "gender", "status", "district", "missing_id", "malformed", "future", "reading"])
    e = dict(event)
    if kind == "age":
        e["child_age"] = rng.choice([0, 45, 99])
    elif kind == "gender":
        e["child_gender"] = rng.choice(["X", "male", ""])
    elif kind == "status":
        e["enrollment_status"] = rng.choice(["unknown", "", "ENROLLED?"])
    elif kind == "district":
        e["district"] = rng.choice(["Atlantis", "TEST DISTRICT", ""])
    elif kind == "missing_id":
        e["event_id"] = ""
    elif kind == "future":
        e["event_time"] = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(timespec="seconds")
    elif kind == "reading":
        e["reading_level"] = 9
    else:
        return json.dumps(e)[:-7]  # cut-off JSON = malformed line
    return json.dumps(e)


def make_batch(n: int, bad_share: float, dup_share: float, districts: list[str], seed: int) -> list[str]:
    """n JSON lines: mostly valid, some defective, some exact re-sends (duplicates)."""
    rng = random.Random(seed)
    now = datetime.now(timezone.utc)
    lines, sent = [], []
    for _ in range(n):
        r = rng.random()
        if sent and r < dup_share:
            lines.append(rng.choice(sent))                 # tablet re-sent the same event
            continue
        ev = make_event(rng, districts, now)
        line = corrupt(ev, rng) if r < dup_share + bad_share else json.dumps(ev)
        lines.append(line)
        sent.append(line)
    return lines
