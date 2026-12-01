"""Tests for the simulated event source (no Spark needed)."""
import json

from pipeline.events import EVENT_FIELDS, RULES, make_batch

DISTRICTS = ["LAHORE", "QUETTA", "SHERANI"]


def parsed(lines):
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append(None)
    return out


def test_valid_events_have_every_field_and_sane_values():
    events = [e for e in parsed(make_batch(400, 0.0, 0.0, DISTRICTS, seed=1)) if e]
    assert len(events) == 400
    for e in events:
        assert set(e) == set(EVENT_FIELDS)
        assert 3 <= e["child_age"] <= 16
        assert e["child_gender"] in {"M", "F", "U"}
        assert e["enrollment_status"] in {"enrolled", "never_enrolled", "dropped_out"}
        assert e["district"] in DISTRICTS
        assert e["reading_level"] is None or 1 <= e["reading_level"] <= 5
    assert len({e["event_id"] for e in events}) == 400


def test_defects_and_duplicates_are_injected():
    lines = make_batch(2000, 0.05, 0.03, DISTRICTS, seed=2)
    events = parsed(lines)
    malformed = sum(e is None for e in events)
    dups = len(lines) - len(set(lines))
    bad = sum(1 for e in events if e and (
        not (3 <= (e["child_age"] or 0) <= 16) or e["child_gender"] not in {"M", "F", "U"}
        or e["district"] not in DISTRICTS or e["event_id"] == ""
        or e["enrollment_status"] not in {"enrolled", "never_enrolled", "dropped_out"}))
    assert malformed > 0 and dups > 0 and bad > 0
    assert 0.02 < (malformed + bad) / len(lines) < 0.10


def test_same_seed_same_batch():
    assert make_batch(50, 0.1, 0.1, DISTRICTS, seed=3) == make_batch(50, 0.1, 0.1, DISTRICTS, seed=3)


def test_rules_are_named_uniquely_and_cover_key_defects():
    names = [n for n, _ in RULES]
    assert len(names) == len(set(names))
    for required in ("malformed_json", "duplicate_event", "bad_age", "unknown_district"):
        assert required in names
