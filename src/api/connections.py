"""Trips with one change: same stop if the buses share one, otherwise a short walk."""

from bisect import bisect_left
from collections import defaultdict
from datetime import timedelta
from math import cos, hypot, radians

MIN_CHANGE = timedelta(minutes=3)
MAX_WAIT = timedelta(hours=2)
MAX_DISTANCE_M = 1000
DETOUR = 1.3  # streets against a straight line
WALK_M_PER_S = 1.3

# Every pair of stops on a trip where passengers can get on and later get off.
RIDES = """
    SELECT o.service_date, o.service_journey_id, o.stop_sequence,
        coalesce(o.line_number, o.line_ref) AS line,
        coalesce(o.stop_headsign, o.trip_headsign) AS headsign,
        o.quay_id AS from_quay_id, d.quay_id AS to_quay_id,
        so.platform_code AS from_platform, sd.platform_code AS to_platform,
        so.stop_name AS from_name, sd.stop_name AS to_name,
        so.lat AS from_lat, so.lon AS from_lon, sd.lat AS to_lat, sd.lon AS to_lon,
        coalesce(so.parent_station, so.quay_id) AS from_place,
        coalesce(sd.parent_station, sd.quay_id) AS to_place,
        o.aimed_departure AS planned_departure,
        po.predicted_delay_s AS departure_delay_s,
        d.aimed_arrival AS planned_arrival,
        coalesce(pd.predicted_delay_s, l.predicted_delay_s) AS arrival_delay_s,
        po.history_level
    FROM planned_calls o
    JOIN planned_calls d ON d.service_date = o.service_date
        AND d.service_journey_id = o.service_journey_id
        AND d.stop_sequence > o.stop_sequence
    JOIN predictions po ON po.service_date = o.service_date
        AND po.service_journey_id = o.service_journey_id
        AND po.stop_sequence = o.stop_sequence
    LEFT JOIN predictions pd ON pd.service_date = d.service_date
        AND pd.service_journey_id = d.service_journey_id
        AND pd.stop_sequence = d.stop_sequence
    LEFT JOIN last_stop_predictions l ON l.service_date = d.service_date
        AND l.service_journey_id = d.service_journey_id
        AND l.stop_sequence = d.stop_sequence
    JOIN stops so ON so.quay_id = o.quay_id
    JOIN stops sd ON sd.quay_id = d.quay_id
    WHERE o.service_date BETWEEN %(first_date)s AND %(last_date)s
        AND o.boarding IS NOT FALSE AND d.alighting IS NOT FALSE
        AND coalesce(pd.predicted_delay_s, l.predicted_delay_s) IS NOT NULL
"""
FIRST_RIDES = f"""{RIDES}
        AND o.quay_id = ANY(%(from)s)
        AND o.aimed_departure >= %(start)s AND o.aimed_departure < %(end)s
    ORDER BY o.aimed_departure, o.service_journey_id, d.stop_sequence
"""
SECOND_RIDES = f"""{RIDES}
        AND d.quay_id = ANY(%(to)s)
        AND o.aimed_departure >= %(start)s AND o.aimed_departure < %(second_end)s
"""
SHARED_STOPS = " AND coalesce(so.parent_station, so.quay_id) = ANY(%(shared)s)"


def leaves(ride):
    return ride["planned_departure"] + timedelta(seconds=ride["departure_delay_s"])


def arrives(ride):
    return ride["planned_arrival"] + timedelta(seconds=ride["arrival_delay_s"])


def distance_m(a, b):
    """Straight line in metres; flat-earth, accurate enough for a walk."""
    (lat, lon), (other_lat, other_lon) = a, b
    east = (lon - other_lon) * cos(radians(lat))
    return 111320 * hypot(lat - other_lat, east)


class Departures:
    """The rides from one place, to find the one that arrives first."""

    def __init__(self, rides):
        self.rides = sorted(rides, key=leaves)
        self.times = [leaves(r) for r in self.rides]
        self.best = [None] * len(rides)  # earliest arrival from here on
        best = None
        for i in range(len(rides) - 1, -1, -1):
            if best is None or arrives(self.rides[i]) <= arrives(best):
                best = self.rides[i]
            self.best[i] = best

    def catch(self, ready):
        i = bisect_left(self.times, ready)
        if i == len(self.times) or leaves(self.best[i]) > ready + MAX_WAIT:
            return None
        return self.best[i]


def group(rides, key):
    groups = defaultdict(list)
    for ride in rides:
        groups[ride[key]].append(ride)
    return {k: Departures(v) for k, v in groups.items()}


def change_at_shared_stop(calls, departures):
    """The second bus that arrives first, boarded at the first stop where that works."""
    best = None
    for call in calls:
        if call["to_place"] not in departures:
            continue
        second = departures[call["to_place"]].catch(arrives(call) + MIN_CHANGE)
        if second and (best is None or arrives(second) < arrives(best[1])):
            best = (call, second, 0)
    return best


def change_by_walking(calls, departures, near):
    """The shortest walk to a second bus that can be caught."""
    options = [
        (metres, i, quay)
        for i, call in enumerate(calls)
        for metres, quay in near[call["to_quay_id"]]
    ]
    for metres, i, quay in sorted(options):
        walk = timedelta(seconds=metres / WALK_M_PER_S)
        second = departures[quay].catch(arrives(calls[i]) + walk + MIN_CHANGE)
        if second:
            return calls[i], second, round(metres)
    return None


def by_trip(first_rides):
    trips = defaultdict(list)
    for ride in first_rides:
        key = (ride["service_date"], ride["service_journey_id"], ride["stop_sequence"])
        trips[key].append(ride)
    return trips.values()


def useful(options):
    """Without trips that leave earlier but arrive no sooner than another one."""
    result = []
    for option in sorted(
        filter(None, options), key=lambda c: leaves(c[0]), reverse=True
    ):
        if not result or arrives(option[1]) < arrives(result[-1][1]):
            result.append(option)
    return result[::-1]


def with_shared_stop(first_rides, second_rides):
    """(first ride, second ride, 0 metres), by predicted departure."""
    departures = group(second_rides, "from_place")
    return useful(change_at_shared_stop(c, departures) for c in by_trip(first_rides))


def with_walk(first_rides, second_rides):
    """(first ride, second ride, walk in metres), by predicted departure."""
    departures = group(second_rides, "from_quay_id")
    starts = {
        r["from_quay_id"]: (r["from_lat"], r["from_lon"])
        for r in second_rides
        if r["from_lat"] is not None
    }
    ends = {r["to_quay_id"]: (r["to_lat"], r["to_lon"]) for r in first_rides}
    near = {
        end: [
            (metres * DETOUR, quay)
            for quay, there in starts.items()
            if here[0] is not None
            and (metres := distance_m(here, there)) <= MAX_DISTANCE_M
        ]
        for end, here in ends.items()
    }
    return useful(change_by_walking(c, departures, near) for c in by_trip(first_rides))
