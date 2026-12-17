import xml.etree.ElementTree as ET
from datetime import date, datetime

NS = "{http://www.siri.org.uk/siri}"


def _text(el, tag):
    child = el.find(NS + tag)
    return child.text.strip() if child is not None and child.text else None


def _time(el, tag):
    value = _text(el, tag)
    return datetime.fromisoformat(value) if value else None


def _bool(value):
    return None if value is None else value.lower() == "true"


def parse(xml_bytes):
    """Return (journeys_parsed, rows) from a SIRI-ET response."""
    root = ET.fromstring(xml_bytes)
    journeys = 0
    rows = []
    for journey in root.iter(NS + "EstimatedVehicleJourney"):
        journeys += 1
        frame = journey.find(NS + "FramedVehicleJourneyRef")
        if frame is None:
            continue
        service_date = _text(frame, "DataFrameRef")
        journey_id = _text(frame, "DatedVehicleJourneyRef")
        if not service_date or not journey_id:
            continue
        line_ref = _text(journey, "LineRef")
        journey_cancelled = _bool(_text(journey, "Cancellation"))
        for call in journey.iter():
            if call.tag not in (NS + "RecordedCall", NS + "EstimatedCall"):
                continue
            order = _text(call, "Order")
            if order is None:
                continue
            call_cancelled = _bool(_text(call, "Cancellation"))
            rows.append({
                "service_date": date.fromisoformat(service_date),
                "service_journey_id": journey_id,
                "line_ref": line_ref,
                "stop_sequence": int(order),
                "quay_id": _text(call, "StopPointRef"),
                "aimed_arrival": _time(call, "AimedArrivalTime"),
                "actual_arrival": _time(call, "ActualArrivalTime"),
                "aimed_departure": _time(call, "AimedDepartureTime"),
                "actual_departure": _time(call, "ActualDepartureTime"),
                "cancelled": call_cancelled if call_cancelled is not None else journey_cancelled,
            })
    return journeys, rows
