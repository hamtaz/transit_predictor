import csv
import gzip
from datetime import date, datetime

BOOLS = {"true": True, "false": False, "": None}


def parse_time(value):
    if not value:
        return None
    if not value.endswith(" UTC"):
        raise ValueError(f"expected a UTC timestamp, got {value!r}")
    return datetime.fromisoformat(value.removesuffix(" UTC") + "+00:00")


def parse_bool(value):
    return BOOLS[value]


def map_row(row):
    """Map one CSV row to stop_calls columns, plus recorded_at for deduplication."""
    return {
        "service_date": date.fromisoformat(row["operatingDate"]),
        "service_journey_id": row["serviceJourneyId"],
        "stop_sequence": int(row["sequenceNr"]),
        "line_ref": row["lineRef"] or None,
        "quay_id": row["stopPointRef"] or None,
        "aimed_arrival": parse_time(row["aimedArrivalTime"]),
        "actual_arrival": parse_time(row["arrivalTime"]),
        "aimed_departure": parse_time(row["aimedDepartureTime"]),
        "actual_departure": parse_time(row["departureTime"]),
        "cancelled": parse_bool(row["journeyCancellation"])
        or parse_bool(row["stopCancellation"]),
        "estimated": parse_bool(row["estimated"]),
        "recorded_at": parse_time(row["recordedAtTime"]),
    }


def read_rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", newline="") as f:
        yield from map(map_row, csv.DictReader(f))
