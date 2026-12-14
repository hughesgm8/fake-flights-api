"""Fake Flights API: a flight search service that runs on your own machine.

Standard library only. Run with `python3 server.py [port]` (default 8101).

The airports are real (4,000 with scheduled service, from OurAirports). The
airlines, schedules and fares are generated: each fictional airline flies from
its real hub airports, schedules repeat day to day, and prices follow distance,
day of week, season and seats left. Everything is seeded from the query, so the
same search always returns the same offers. The server reads data/airports.csv,
writes nothing to disk, makes no network calls and listens on 127.0.0.1 only.
"""

import csv
import hashlib
import json
import math
import random
import re
import sys
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

DEFAULT_PORT = 8101
CURRENCY = "GBP"
MAX_PASSENGERS = 9
MAX_DAYS_AHEAD = 330
CABINS = ["economy", "premium_economy", "business", "first"]

# ----- airports -----

def _fold(text):
    """Lower case without accents, so 'krakow' finds 'Kraków'."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _load_airports():
    path = Path(__file__).resolve().parent / "data" / "airports.csv"
    out = {}
    for r in csv.DictReader(open(path, encoding="utf-8")):
        r["latitude"], r["longitude"] = float(r["latitude"]), float(r["longitude"])
        r["_search"] = _fold(" ".join([r["iata_code"], r["name"], r["city_name"], r["municipality"], r["keywords"]]))
        out[r["iata_code"]] = r
    return out


AIRPORTS = _load_airports()


def airport_json(code, brief=False):
    a = AIRPORTS[code]
    if brief:
        return {"iata_code": code, "name": a["name"], "city_name": a["city_name"],
                "country_code": a["country_code"], "time_zone": a["time_zone"]}
    return {"iata_code": code, "icao_code": a["icao_code"] or None, "name": a["name"],
            "city_name": a["city_name"], "municipality": a["municipality"], "country_code": a["country_code"],
            "region_code": a["region_code"], "latitude": a["latitude"], "longitude": a["longitude"],
            "size": a["size"], "time_zone": a["time_zone"]}


@lru_cache(maxsize=None)
def _tz(code):
    return ZoneInfo(AIRPORTS[code]["time_zone"])


@lru_cache(maxsize=None)
def km(a, b):
    """Great-circle distance between two airports."""
    A, B = AIRPORTS[a], AIRPORTS[b]
    la1, lo1, la2, lo2 = map(math.radians, (A["latitude"], A["longitude"], B["latitude"], B["longitude"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


# ----- airlines (fictional), flying from real hubs -----
# (code, name, hubs or bases, home continents, model, alliance, price factor)

AIRLINES = [
    ("AU", "Aurora Airways", ["LHR", "MAN"], ["EU"], "network", "Skyline", 1.10),
    ("CQ", "Cormorant Air", ["CDG"], ["EU", "AF"], "network", "Horizon", 1.04),
    ("LW", "Lowland Air", ["AMS"], ["EU"], "network", "Skyline", 1.00),
    ("RH", "Rheinair", ["FRA", "MUC"], ["EU"], "network", "Polaris", 1.08),
    ("SZ", "Solano Air", ["MAD"], ["EU", "SA"], "network", "Skyline", 0.95),
    ("NV", "Nordvik", ["CPH", "HEL"], ["EU"], "network", "Polaris", 1.02),
    ("BP", "Bosphorus Air", ["IST"], ["EU", "AS"], "network", "Polaris", 0.90),
    ("DW", "Dunes Airways", ["DXB"], ["AS"], "network", "Horizon", 1.00),
    ("PG", "Pearl Gulf", ["DOH"], ["AS", "AF"], "network", "Skyline", 0.98),
    ("LT", "Lotus Air", ["SIN"], ["AS", "OC"], "network", "Polaris", 1.05),
    ("HP", "Harbour Pacific", ["HKG"], ["AS"], "network", "Skyline", 1.03),
    ("KM", "Kumo Airlines", ["HND", "NRT"], ["AS"], "network", "Horizon", 1.06),
    ("MO", "Monsoon Air", ["DEL", "BOM"], ["AS"], "network", "Polaris", 0.85),
    ("CR", "Cirrus Atlantic", ["JFK", "BOS"], ["NA"], "network", "Horizon", 1.12),
    ("PR", "Prairie Air", ["ORD", "DEN"], ["NA"], "network", "Polaris", 1.00),
    ("PF", "Pacifica", ["LAX", "SFO", "SEA"], ["NA", "OC"], "network", "Skyline", 1.05),
    ("MP", "Maple Air", ["YYZ", "YVR"], ["NA"], "network", "Polaris", 1.02),
    ("AG", "Aguila", ["MEX"], ["NA", "SA"], "network", "Horizon", 0.92),
    ("AD", "Andes Air", ["BOG", "LIM", "SCL", "GRU"], ["SA"], "network", "Skyline", 0.95),
    ("BB", "Baobab Airways", ["ADD", "NBO"], ["AF"], "network", "Polaris", 0.92),
    ("FY", "Fynbos Air", ["JNB", "CPT"], ["AF"], "network", "Horizon", 0.97),
    ("SW", "Sahara Wings", ["CMN", "CAI"], ["AF", "EU"], "network", "Skyline", 0.88),
    ("SC", "Southern Cross Air", ["SYD", "MEL"], ["OC"], "network", "Horizon", 1.08),
    ("TS", "Tasman Air", ["AKL"], ["OC"], "network", "Polaris", 1.02),
    ("JD", "Jade Air", ["PEK", "PVG", "CAN"], ["AS"], "network", "Horizon", 0.95),
    ("NS", "Nusantara Air", ["CGK", "DPS"], ["AS"], "network", "Skyline", 0.90),
    ("ST", "Steppe Air", ["TAS", "ALA"], ["AS"], "network", "Polaris", 0.85),
    ("TY", "Taiga Air", ["SVO", "OVB"], ["EU", "AS"], "network", "Polaris", 0.85),
    ("GY", "Geysir Air", ["KEF"], ["EU", "NA"], "network", "Skyline", 1.00),
    ("NW", "Northwind", ["ANC", "YYC", "SEA"], ["NA"], "network", "Polaris", 1.00),
    ("TW", "Trade Wind", ["PTY", "SJU", "MIA"], ["NA", "SA"], "network", "Skyline", 0.95),
    ("CL", "Coral Air", ["POM", "BNE"], ["OC"], "network", "Skyline", 1.00),
    ("PI", "Pacific Isles", ["NAN", "PPT"], ["OC"], "network", "Horizon", 1.05),
    ("HM", "Harmattan Air", ["LOS", "ACC", "DSS"], ["AF"], "network", "Horizon", 0.95),
    ("BQ", "Bluecrest", ["STN", "DUB", "BGY", "CRL", "BCN", "KRK"], ["EU"], "low_cost", None, 0.55),
    ("LQ", "Lumen Air", ["LGW", "MAN", "BER", "LIS", "MXP", "BRS"], ["EU"], "low_cost", None, 0.62),
    ("KQ", "Kestrel", ["BHX", "BUD", "WAW", "OTP", "EDI", "NCL"], ["EU"], "low_cost", None, 0.58),
    ("JS", "Jetsun", ["KUL", "BKK", "SIN", "MNL"], ["AS"], "low_cost", None, 0.55),
    ("SB", "Sunbird", ["LAS", "MCO", "DFW", "ATL", "PHX"], ["NA"], "low_cost", None, 0.60),
]
AIRLINE = {a[0]: dict(zip(["code", "name", "hubs", "home", "model", "alliance", "factor"], a))
           for a in AIRLINES if all(h in AIRPORTS for h in a[2])}
NETWORK = [a for a in AIRLINE.values() if a["model"] == "network"]
HUBS = sorted({h for a in NETWORK for h in a["hubs"]})

BRANDS = {   # (name, price factor, checked bags, bag kg, change penalty or None if not allowed, refund penalty)
    ("network", "economy"): [("Economy Light", 1.00, 0, 23, None, None), ("Economy Standard", 1.22, 1, 23, 60, None),
                             ("Economy Flex", 1.65, 1, 23, 0, 0)],
    ("low_cost", "economy"): [("Basic", 1.00, 0, 20, None, None), ("Regular", 1.38, 1, 20, 45, None),
                              ("Plus", 1.80, 1, 23, 0, None)],
    ("network", "premium_economy"): [("Premium Economy", 1.0, 2, 23, 75, None), ("Premium Flex", 1.25, 2, 23, 0, 0)],
    ("network", "business"): [("Business", 1.0, 2, 32, 0, 150), ("Business Flex", 1.25, 2, 32, 0, 0)],
    ("network", "first"): [("First", 1.0, 3, 32, 0, 0)],
}
AIRCRAFT = {"AT7": "ATR 72-600", "DH4": "De Havilland Dash 8-400", "E90": "Embraer E190", "223": "Airbus A220-300",
            "32N": "Airbus A320neo", "32Q": "Airbus A321neo", "738": "Boeing 737-800", "7M8": "Boeing 737 MAX 8",
            "788": "Boeing 787-8", "789": "Boeing 787-9", "333": "Airbus A330-300", "359": "Airbus A350-900",
            "77W": "Boeing 777-300ER", "388": "Airbus A380-800"}

CRUISE_KMH = 830
TAXI_MIN = 30


def _rng(*parts):
    seed = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _chance(p, *parts):
    return _rng(*parts).random() < p


def _near_hub(airline, code, limit):
    return any(km(code, h) <= limit for h in airline["hubs"])


NO_LOW_COST = {"LHR", "LCY", "HND", "JFK", "DXB", "DOH"}
# Airports limited by law to nearby flights: Itami is domestic only; LaGuardia and Reagan have perimeter rules.
MAX_RANGE_KM = {"ITM": 0, "LGA": 2400, "DCA": 2100}
# Holiday airports that low-cost carriers fly to from bases and big regional airports alike.
LEISURE = {"PMI", "IBZ", "MAH", "FAO", "AGP", "ALC", "TFS", "LPA", "ACE", "FUE", "SPU", "DBV", "HER", "RHO",
           "CFU", "KGS", "ZTH", "JMK", "JTR", "PFO", "LCA", "DLM", "AYT", "BJV", "OLB", "CAG", "CTA", "PMO",
           "NAP", "BRI", "MLA", "FNC", "NCE", "TIV", "VAR", "BOJ"}
NO_SCHEDULED = {"PRM"}   # OurAirports calls Portimao medium, but it has no scheduled flights


@lru_cache(maxsize=None)
def _near_large(code):
    return any(km(code, x) < 35 for x, a in AIRPORTS.items() if a["size"] == "large" and x != code)


def serves(airline, code):
    a = AIRPORTS[code]
    if code in NO_SCHEDULED:
        return False
    if code in airline["hubs"]:
        return True
    if airline["model"] == "low_cost":
        # Not at slot-bound hubs, nor at small fields next to a big airport (Cascais beside Lisbon).
        return (a["continent"] in airline["home"] and code not in NO_LOW_COST and
                (a["size"] == "large" or (a["size"] == "medium" and not _near_large(code))))
    if a["continent"] in airline["home"]:
        return a["size"] != "small" or _near_hub(airline, code, 2500)
    return a["size"] == "large"


@lru_cache(maxsize=200000)
def flies(code, a, b):
    """Whether airline `code` flies a and b non-stop (both ways)."""
    if a > b:
        a, b = b, a
    al, d = AIRLINE[code], km(a, b)
    if d < 200 or not (serves(al, a) and serves(al, b)):   # shorter trips go by road or rail
        return False
    for x, y in ((a, b), (b, a)):
        if x in MAX_RANGE_KM and (d > MAX_RANGE_KM[x] if MAX_RANGE_KM[x]
                                  else AIRPORTS[x]["country_code"] != AIRPORTS[y]["country_code"]):
            return False
    sizes = {AIRPORTS[a]["size"], AIRPORTS[b]["size"]}
    if al["model"] == "low_cost":
        if d > 3800:
            return False
        bases = (a in al["hubs"]) + (b in al["hubs"])
        if bases < 2 and (a in LEISURE) != (b in LEISURE):   # a holiday airport counts as a base, but not to another
            bases += 1
        if bases == 2:
            p = 1.0
        elif bases == 1:
            p = 0.8 if sizes == {"large"} else 0.35
        else:
            p = 0.06 if sizes == {"large"} else 0.0
        return _chance(p, "route", code, a, b)
    if a not in al["hubs"] and b not in al["hubs"]:
        return False
    other = b if a in al["hubs"] else a
    o = AIRPORTS[other]
    if d > 15500 or ("small" in sizes and d > 2500) or (d > 4500 and o["size"] != "large"):
        return False
    if other in HUBS:
        return True
    p = {"large": 0.9 if o["continent"] in al["home"] else 0.55, "medium": 0.5, "small": 0.35}[o["size"]]
    return _chance(p, "route", code, a, b)


def _seg_minutes(a, b):
    """Block time; eastbound is quicker with the jet stream."""
    east = ((AIRPORTS[b]["longitude"] - AIRPORTS[a]["longitude"] + 540) % 360) - 180 > 0
    return int(round((km(a, b) / CRUISE_KMH * 60 * (0.94 if east else 1.06) + TAXI_MIN) / 5) * 5)


@lru_cache(maxsize=100000)
def schedule(code, a, b):
    """The flights airline `code` runs from a to b: [(flight number, local departure minute, weekdays)].
    Seeded by route, not date, so the timetable repeats from week to week."""
    rng = _rng("schedule", code, a, b)
    d = km(a, b)
    sizes = sorted([AIRPORTS[a]["size"], AIRPORTS[b]["size"]])
    if d > 7000:
        freq = 1
    elif d > 4000 or AIRLINE[code]["model"] == "low_cost":
        freq = rng.choice([1, 1, 2])
    else:
        freq = {("large", "large"): 3, ("large", "medium"): 2}.get(tuple(sizes), 1) + rng.choice([0, 0, 1])
    days = set(range(7))
    if freq == 1 and "large" not in sizes:
        days = set(rng.sample(range(7), rng.choice([3, 4, 5, 7])))
    out = []
    span = (22 * 60 + 30 - 6 * 60) // freq // 5 * 5
    for i in range(freq):
        dep = 6 * 60 + i * span + rng.randrange(0, max(span - 30, 5), 5)
        if d > 7000 and rng.random() < 0.5:
            dep = rng.randrange(19 * 60, 23 * 60 + 30, 5)   # overnight long-haul
        if d > 4500 and AIRPORTS[a]["longitude"] < -30 < AIRPORTS[b]["longitude"] < 60 and rng.random() < 0.85:
            dep = rng.randrange(17 * 60, 23 * 60, 5)   # Americas to Europe and Africa: mostly overnight
        number = rng.randrange(1, 300) if d > 4000 else rng.randrange(300, 3000)
        out.append((f"{code}{number}", dep, frozenset(days)))
    return out


@lru_cache(maxsize=100000)
def aircraft(code, a, b):
    rng = _rng("aircraft", code, min(a, b), max(a, b))
    d, sizes = km(a, b), {AIRPORTS[a]["size"], AIRPORTS[b]["size"]}
    if "small" in sizes or d < 400:
        pick = ["AT7", "DH4", "E90", "223"]
    elif d < 4000:
        pick = ["32N", "738"] if AIRLINE[code]["model"] == "low_cost" else ["32N", "32Q", "7M8", "223"]
    elif d < 7500:
        pick = ["788", "333", "789"]
    else:
        pick = ["789", "359", "77W"] + (["388"] if sizes == {"large"} else [])
    return rng.choice(pick)


# ----- itineraries -----

def paths(o, d, max_connections):
    """Airport sequences with the airline for each hop. Connections only at network hubs,
    on one airline or within one alliance."""
    direct = km(o, d)
    found = [[(c, o, d)] for c in AIRLINE if flies(c, o, d)]
    if max_connections >= 1:
        for h in HUBS:
            if h in (o, d) or km(o, h) + km(h, d) > direct * 1.2 + 400 or min(km(o, h), km(h, d)) < 300:
                continue   # no long detours, and no short feeder hops (Bristol to Naples via Manchester)
            # No backtracking: the hub must not be far beyond the destination, nor send you back
            # away from it (Gatwick to Barcelona via Manchester).
            # The first hop must also make headway (Singapore to Tokyo via Jakarta goes the wrong way).
            if km(o, h) > direct + 100 or km(h, d) > direct * 1.12 or km(h, d) > direct - 0.25 * km(o, h) + 200:
                continue
            for c1 in AIRLINE:
                if AIRLINE[c1]["model"] != "network" or not flies(c1, o, h):
                    continue
                for c2 in AIRLINE:
                    if AIRLINE[c2]["model"] == "network" and _partners(c1, c2) and flies(c2, h, d):
                        found.append([(c1, o, h), (c2, h, d)])
    if max_connections >= 2 and len(found) < 8 and direct > 3000:   # two stops only for long trips
        for h1 in HUBS:
            if h1 in (o, d) or km(o, h1) > direct * 1.1 + 400 or km(o, h1) < 300:
                continue
            for h2 in HUBS:   # every hop must get closer to the destination and further from the origin
                if h2 in (o, d, h1) or not km(h2, d) < km(h1, d) < direct or not km(o, h1) < km(o, h2) \
                        or km(o, h1) + km(h1, h2) + km(h2, d) > direct * 1.3 + 600:
                    continue
                for c1 in AIRLINE:
                    if AIRLINE[c1]["model"] != "network" or not flies(c1, o, h1):
                        continue
                    for c2 in AIRLINE:
                        if not (AIRLINE[c2]["model"] == "network" and _partners(c1, c2) and flies(c2, h1, h2)):
                            continue
                        for c3 in AIRLINE:
                            if AIRLINE[c3]["model"] == "network" and _partners(c1, c3) and flies(c3, h2, d):
                                found.append([(c1, o, h1), (c2, h1, h2), (c3, h2, d)])
    return found


def _partners(c1, c2):
    return c1 == c2 or (AIRLINE[c1]["alliance"] is not None and AIRLINE[c1]["alliance"] == AIRLINE[c2]["alliance"])


def _departures(code, a, b, day):
    """Flights of the airline from a to b leaving on the local date `day`, as (number, UTC departure)."""
    out = []
    for number, minute, days in schedule(code, a, b):
        if day.weekday() in days:
            local = datetime.combine(day, time(minute // 60, minute % 60), _tz(a))
            out.append((number, local.astimezone(timezone.utc)))
    return out


def _segment(code, a, b, number, dep_utc):
    mins = _seg_minutes(a, b)
    arr_utc = dep_utc + timedelta(minutes=mins)
    return {"code": code, "a": a, "b": b, "number": number, "dep": dep_utc, "arr": arr_utc, "mins": mins}


def itineraries(o, d, day, max_connections):
    """Concrete journeys leaving o on the local date `day`, fastest first."""
    out = []
    for path in paths(o, d, max_connections):
        c, a, b = path[0]
        for number, dep in _departures(c, a, b, day):
            segs = [_segment(c, a, b, number, dep)]
            for c2, a2, b2 in path[1:]:
                prev = segs[-1]
                mct = 90 if prev["mins"] > 300 or _seg_minutes(a2, b2) > 300 else 60
                local_day = prev["arr"].astimezone(_tz(a2)).date()
                options = [(n, t) for dd in (local_day, local_day + timedelta(days=1))
                           for n, t in _departures(c2, a2, b2, dd)
                           if prev["arr"] + timedelta(minutes=mct) <= t <= prev["arr"] + timedelta(hours=10)]
                if not options:
                    segs = None
                    break
                n, t = min(options, key=lambda x: x[1])
                segs.append(_segment(c2, a2, b2, n, t))
            if segs:
                out.append(segs)
    out.sort(key=lambda s: (s[-1]["arr"] - s[0]["dep"], len(s)))
    if out:   # drop journeys far slower than the fastest
        best = out[0][-1]["arr"] - out[0][0]["dep"]
        out = [s for s in out if s[-1]["arr"] - s[0]["dep"] <= max(best * 2.2, best + timedelta(hours=8))]
    seen, unique = set(), []
    for s in out:
        key = tuple(x["number"] for x in s)
        if key not in seen:
            seen.add(key)
            unique.append(s)
    return unique[:30]


# ----- offers -----

def _iso_duration(minutes):
    h, m = divmod(int(minutes), 60)
    return f"PT{h}H{m}M" if m else f"PT{h}H"


def _money(x):
    return f"{x:.2f}"


def _cabin_on(segment_code, segment_km, wanted):
    """The cabin flown on a segment: the one asked for, or the best lower one the flight has."""
    al = AIRLINE[segment_code]
    have = ["economy"] if al["model"] == "low_cost" else (
        ["economy", "business"] if segment_km < 4000 else ["economy", "premium_economy", "business"]
        + (["first"] if segment_km > 5000 and al["factor"] >= 1.05 else []))
    return max((c for c in have if CABINS.index(c) <= CABINS.index(wanted)), key=CABINS.index)


def _slice_json(segs, cabin):
    o, d = segs[0]["a"], segs[-1]["b"]
    dep, arr = segs[0]["dep"].astimezone(_tz(o)), segs[-1]["arr"].astimezone(_tz(d))
    mins = int((segs[-1]["arr"] - segs[0]["dep"]).total_seconds() // 60)
    out = []
    for i, s in enumerate(segs):
        al = AIRLINE[s["code"]]
        ac = aircraft(s["code"], s["a"], s["b"])
        seg = {
            "marketing_carrier": {"iata_code": al["code"], "name": al["name"]},
            "operating_carrier": {"iata_code": al["code"], "name": al["name"]},
            "flight_number": s["number"],
            "aircraft": {"iata_code": ac, "name": AIRCRAFT[ac]},
            "origin": s["a"], "destination": s["b"],
            "departing_at": s["dep"].astimezone(_tz(s["a"])).isoformat(),
            "arriving_at": s["arr"].astimezone(_tz(s["b"])).isoformat(),
            "duration": _iso_duration(s["mins"]), "duration_minutes": s["mins"],
            "distance_km": round(km(s["a"], s["b"])),
            "cabin_class": _cabin_on(s["code"], km(s["a"], s["b"]), cabin),
        }
        if i + 1 < len(segs):
            seg["layover_minutes_after"] = int((segs[i + 1]["dep"] - s["arr"]).total_seconds() // 60)
        out.append(seg)
    return {"origin": airport_json(o, brief=True), "destination": airport_json(d, brief=True),
            "departing_at": dep.isoformat(), "arriving_at": arr.isoformat(),
            "duration": _iso_duration(mins), "duration_minutes": mins,
            "stops": len(segs) - 1, "via": [s["b"] for s in segs[:-1]], "segments": out}


DOW = [0.92, 0.88, 0.88, 0.97, 1.15, 1.02, 1.12]                        # Monday first
MONTH = [0.85, 0.82, 0.92, 1.0, 1.0, 1.08, 1.25, 1.28, 1.0, 0.95, 0.85, 1.15]


def _slice_fare(segs, cabin, day):
    """Base fare for one adult on one slice, before the brand factor."""
    o, d = segs[0]["a"], segs[-1]["b"]
    dist = km(o, d)
    fare = 20 + 0.05 * dist if dist < 1500 else 45 + 0.032 * dist
    owner = AIRLINE[segs[0]["code"]]
    fare *= owner["factor"] * (1 - 0.07 * (len(segs) - 1)) * DOW[day.weekday()] * MONTH[day.month - 1]
    hour = segs[0]["dep"].astimezone(_tz(o)).hour
    fare *= 1.1 if hour in (7, 8, 9, 17, 18, 19) else (0.88 if hour >= 21 or hour < 6 else 1.0)
    fare *= _rng("noise", segs[0]["number"], day.isoformat()).uniform(0.85, 1.25)
    long = dist > 4000
    # Long-haul business is about seven to eight times economy, as on real flagship routes.
    fare *= {"economy": 1, "premium_economy": 2.2 if long else 1.4, "business": 7.5 if long else 2.6,
             "first": 13.0 if long else 4.0}[max((s_cabin for s_cabin in (_cabin_on(s["code"], km(s["a"], s["b"]), cabin) for s in segs)),
                               key=CABINS.index)]
    return fare


def _slice_tax(segs, cabin):
    o, dist = segs[0]["a"], km(segs[0]["a"], segs[-1]["b"])
    tax = 8 + min(0.006 * dist, 60)
    if AIRPORTS[o]["country_code"] == "GB":   # UK departure tax, higher outside economy
        tax += (13 if dist < 2000 else 88) * (1 if cabin == "economy" else 2)
    return tax


def _seats(segs, cabin, day):
    roll = _rng("seats", segs[0]["number"], day.isoformat(), cabin).random()
    return 9 if roll < 0.45 else 1 + int(roll * 100) % 8


def search(o, d, dep_day, ret_day, adults, children, infants, cabin, max_connections):
    out_its = itineraries(o, d, dep_day, max_connections)
    back_its = itineraries(d, o, ret_day, max_connections) if ret_day else [None]
    if cabin != "economy":   # keep journeys with the cabin on at least one flight (the longest, usually)
        out_its = [s for s in out_its if any(_cabin_on(x["code"], km(x["a"], x["b"]), cabin) == cabin for x in s)]
        back_its = [s for s in back_its if s is None or
                    any(_cabin_on(x["code"], km(x["a"], x["b"]), cabin) == cabin for x in s)]
    pairs = []
    for out in out_its[:15]:
        backs = [b for b in back_its if b is None or (_partners(out[0]["code"], b[0]["code"])
                                                       and b[0]["dep"] > out[-1]["arr"] + timedelta(hours=2))]
        pairs += [(out, b) for b in backs[:3]]
    offers = []
    for out, back in pairs:
        owner = AIRLINE[out[0]["code"]]
        slices = [out] + ([back] if back else [])
        base_adult = sum(_slice_fare(s, cabin, dep_day if s is out else ret_day) for s in slices)
        base_adult *= 0.92 if back else 1.0
        tax_adult = sum(_slice_tax(s, cabin) for s in slices)
        seats = min(_seats(s, cabin, dep_day if s is out else ret_day) for s in slices)
        if seats < adults + children:   # infants sit on a lap
            continue
        if seats <= 3:
            base_adult *= 1.1
        brand_cabin = cabin if (owner["model"], cabin) in BRANDS else "economy"
        for name, factor, bags, kg, change, refund in BRANDS[(owner["model"], brand_cabin)]:
            ba = base_adult * factor
            people = [("adult", adults, ba, tax_adult), ("child", children, ba * (1.0 if owner["model"] == "low_cost" else 0.75), tax_adult),
                      ("infant_without_seat", infants, ba * 0.1, tax_adult * 0.3)]
            breakdown = [{"passenger_type": t, "quantity": n, "base_amount_each": _money(round(b)),
                          "tax_amount_each": _money(round(x, 2)), "total_amount_each": _money(round(b) + round(x, 2))}
                         for t, n, b, x in people if n]
            base = sum(round(b) * n for _, n, b, _ in people)
            tax = round(sum(round(x, 2) * n for _, n, _, x in people), 2)
            total_km = sum(km(s["a"], s["b"]) for sl in slices for s in sl)
            co2 = total_km * (0.09 if total_km < 3000 else 0.075) * {"economy": 1, "premium_economy": 1.5,
                                                                     "business": 3, "first": 4}[cabin]
            key = "|".join([o, d, str(dep_day), str(ret_day), cabin, name] + [s["number"] for sl in slices for s in sl])
            offers.append({
                "id": "off_" + hashlib.sha256(key.encode()).hexdigest()[:20],
                "owner": {"iata_code": owner["code"], "name": owner["name"]},
                "cabin_class": cabin,
                "fare_brand_name": name,
                "total_amount": _money(base + tax), "base_amount": _money(base), "tax_amount": _money(tax),
                "total_currency": CURRENCY,
                "passengers": breakdown,
                "seats_available": seats,
                "baggage_per_passenger": {"carry_on": 1, "checked": bags, "checked_weight_kg": kg if bags else None},
                "conditions": {
                    "change_before_departure": {"allowed": change is not None,
                                                "penalty_amount": _money(change) if change is not None else None,
                                                "penalty_currency": CURRENCY if change is not None else None},
                    "refund_before_departure": {"allowed": refund is not None,
                                                "penalty_amount": _money(refund) if refund is not None else None,
                                                "penalty_currency": CURRENCY if refund is not None else None},
                },
                "total_emissions_kg": str(round(co2 * (adults + children))),
                "total_duration_minutes": sum(int((s[-1]["arr"] - s[0]["dep"]).total_seconds() // 60) for s in slices),
                "slices": [_slice_json(s, cabin) for s in slices],
            })
    return offers


# ----- HTTP -----

DOCS = f"""Fake Flights API (v1). JSON in and out. Read-only: search, no booking.

Prices in {CURRENCY}, as decimal strings ("123.45"). Dates are YYYY-MM-DD. Times are local to each
airport, ISO 8601 with UTC offset. Durations are ISO 8601 ("PT2H5M") with a duration_minutes twin.
Lists come as {{"data": [...], "meta": {{...}}}}; one item as {{"data": {{...}}}}.
Errors come as {{"errors": [{{"status", "code", "title", "detail", "source": {{"parameter"}}}}]}}.
Unknown or repeated query parameters are a 400 error.

GET /v1/airports?q=TEXT&city=London&country_code=GB&size=large&limit=20
    Airports with scheduled flights (about 4,000, worldwide). q matches code, name, city or other names,
    accents ignored. city matches city_name exactly: city=London&country_code=GB gives London's airports.
    City codes such as LON are not airports; search each airport of the city instead.
GET /v1/airports/{{iata_code}}
GET /v1/airlines
    The airlines in this API (fictional), their hubs and alliances.
GET /v1/flights/search?origin=MAN&destination=BCN&departure_date=YYYY-MM-DD&return_date=YYYY-MM-DD
        &adults=2&children=0&infants=0&cabin_class=economy&max_connections=2&sort=price&limit=50
    origin and destination are IATA airport codes. return_date is optional (leave it out for one way).
    Only fares with a seat for every adult and child are returned (seats_available is at least that).
    adults 1 to {MAX_PASSENGERS} (12 and over); children (2 to 11) and infants (under 2, on a lap) 0 to {MAX_PASSENGERS},
    with infants no more than adults and everyone together at most {MAX_PASSENGERS}.
    cabin_class: {", ".join(CABINS)}. max_connections 0 to 2 (default 2), per direction.
    sort: price (default) or duration. limit 1 to 200 (default 50).
    Dates from today up to {MAX_DAYS_AHEAD} days ahead. An empty data list means no flights on that route and date.
    Each slice has stops and via (the connecting airports' IATA codes, in order: ["AMS"]).
    For an open jaw (into one city, home from another) search two one-way trips. There is no filter
    on times: filter departing_at and arriving_at yourself.
    Some airports only serve nearby places: Osaka Itami (ITM) is domestic, so fly Osaka abroad from KIX.

The same query always returns the same offers.
"""


# IATA codes for cities with several airports. Searches need airport codes, so these get a helpful 404.
METRO_CODES = {"LON": ("London", "GB"), "PAR": ("Paris", "FR"), "NYC": ("New York City", "US"), "MIL": ("Milan", "IT"), "ROM": ("Rome", "IT"),
               "TYO": ("Tokyo", "JP"), "OSA": ("Osaka", "JP"), "SEL": ("Seoul", "KR"), "BJS": ("Beijing", "CN"), "MOW": ("Moscow", "RU"),
               "STO": ("Stockholm", "SE"), "WAS": ("Washington", "US"), "CHI": ("Chicago", "US"), "BUE": ("Buenos Aires", "AR"),
               "SAO": ("São Paulo", "BR"), "RIO": ("Rio de Janeiro", "BR"), "YTO": ("Toronto", "CA"), "YMQ": ("Montréal", "CA"),
               "JKT": ("Jakarta", "ID"), "BUH": ("Bucharest", "RO"), "REK": ("Reykjavík", "IS")}


class ApiError(Exception):
    def __init__(self, status, code, detail, parameter=None):
        super().__init__(detail)
        self.status, self.code, self.detail, self.parameter = status, code, detail, parameter

    def json(self):
        titles = {400: "Bad request", 404: "Not found", 405: "Method not allowed"}
        err = {"status": self.status, "code": self.code, "title": titles[self.status], "detail": self.detail}
        if self.parameter:
            err["source"] = {"parameter": self.parameter}
        return {"errors": [err]}


def _one(qs, name, required=False):
    v = qs.get(name, [""])[0].strip()
    if required and not v:
        raise ApiError(400, "MISSING_PARAMETER", f"'{name}' is required.", name)
    return v


def _airport_param(qs, name):
    code = _one(qs, name, required=True).upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ApiError(400, "INVALID_PARAMETER", f"'{name}' must be a three-letter IATA airport code, such as LHR.", name)
    if code in METRO_CODES:
        city, country = METRO_CODES[code]
        codes = ", ".join(a["iata_code"] for a in AIRPORTS.values()
                          if a["city_name"] == city and a["country_code"] == country and a["size"] != "small")
        raise ApiError(404, "UNKNOWN_AIRPORT", f"'{code}' is a city code; this API needs an airport code. {city}'s airports "
                       f"are {codes}: search each one, or list them with GET /v1/airports?city={city.replace(' ', '+')}&country_code={country}.", name)
    if code not in AIRPORTS:
        raise ApiError(404, "UNKNOWN_AIRPORT",
                       f"No airport with scheduled flights has the code '{code}'. Find codes with GET /v1/airports?q=.", name)
    return code


def _date_param(qs, name, required=False):
    v = _one(qs, name, required)
    if not v:
        return None
    try:
        d = date.fromisoformat(v)
    except ValueError:
        raise ApiError(400, "INVALID_DATE", f"'{name}' must be a date in the form YYYY-MM-DD, got '{v}'.", name)
    if d < date.today():
        raise ApiError(400, "DATE_IN_PAST", f"'{name}' is in the past ({v}).", name)
    last = date.today() + timedelta(days=MAX_DAYS_AHEAD)
    if d > last:
        raise ApiError(400, "DATE_TOO_FAR", f"'{name}' is more than {MAX_DAYS_AHEAD} days ahead ({v}); "
                       f"the last allowed date is {last.isoformat()}.", name)
    return d


def _int_param(qs, name, default, lo, hi):
    v = _one(qs, name)
    if not v:
        return default
    if not re.fullmatch(r"\d+", v) or not lo <= int(v) <= hi:
        raise ApiError(400, "INVALID_PARAMETER", f"'{name}' must be a whole number from {lo} to {hi}, got '{v}'.", name)
    return int(v)


def _choice_param(qs, name, options, default):
    v = _one(qs, name).lower() or default
    if v not in options:
        raise ApiError(400, "INVALID_PARAMETER", f"'{name}' must be one of: {', '.join(options)}; got '{v}'.", name)
    return v


def _known(qs, *names):
    unknown = sorted(set(qs) - set(names))
    if unknown:
        hint = f"Parameters here: {', '.join(names)}." if names else "This endpoint takes no parameters."
        raise ApiError(400, "UNKNOWN_PARAMETER", f"Unknown parameter '{unknown[0]}'. {hint}", unknown[0])
    twice = sorted(k for k, v in qs.items() if len(v) > 1)
    if twice:
        raise ApiError(400, "DUPLICATE_PARAMETER", f"'{twice[0]}' is given more than once; give it once.", twice[0])


def route(path, qs):
    """Return (status, body) for a GET request; body is a dict, or a str for plain text."""
    path = path.rstrip("/") or "/"
    if path in ("/", "/v1", "/v1/docs"):
        return 200, DOCS
    if path == "/v1/airports":
        _known(qs, "q", "city", "country_code", "size", "limit")
        q = _fold(_one(qs, "q"))
        country = _one(qs, "country_code").upper()
        city = _fold(_one(qs, "city"))
        size = _choice_param(qs, "size", ["any", "large", "medium", "small"], "any")
        limit = _int_param(qs, "limit", 20, 1, 500)
        found = [a for a in AIRPORTS.values() if (not q or q in a["_search"])
                 and (not country or a["country_code"] == country) and (not city or _fold(a["city_name"]) == city) and (size == "any" or a["size"] == size)]
        rank = {"large": 0, "medium": 1, "small": 2}
        found.sort(key=lambda a: (a["iata_code"].lower() != q, _fold(a["city_name"]) != q,
                                  not _fold(a["city_name"]).startswith(q), rank[a["size"]], a["name"]))
        meta = {"count": min(len(found), limit), "total": len(found)}
        if city and not found:
            near = sorted({a["city_name"] for a in AIRPORTS.values() if city in _fold(a["city_name"])})[:5]
            meta["note"] = (f"No airport serves a city called '{_one(qs, 'city')}'. "
                            + (f"Similar names: {', '.join(near)}. " if near else "") + "Try q= to search more widely.")
        return 200, {"data": [airport_json(a["iata_code"]) for a in found[:limit]], "meta": meta}
    m = re.fullmatch(r"/v1/airports/([A-Za-z]{3})", path)
    if m:
        _known(qs)
        return 200, {"data": airport_json(_airport_param({"code": [m.group(1)]}, "code"))}
    if path == "/v1/airlines":
        _known(qs)
        data = [{"iata_code": a["code"], "name": a["name"], "model": a["model"], "alliance": a["alliance"],
                 "hubs": a["hubs"], "home_continents": a["home"]} for a in AIRLINE.values()]
        return 200, {"data": data, "meta": {"count": len(data), "note": "These airlines are fictional."}}
    if path == "/v1/flights/search":
        _known(qs, "origin", "destination", "departure_date", "return_date", "adults", "children", "infants",
               "cabin_class", "max_connections", "sort", "limit")
        o, d = _airport_param(qs, "origin"), _airport_param(qs, "destination")
        if o == d:
            raise ApiError(400, "INVALID_PARAMETER", "'origin' and 'destination' must be different airports.", "destination")
        dep = _date_param(qs, "departure_date", required=True)
        ret = _date_param(qs, "return_date")
        if ret and ret < dep:
            raise ApiError(400, "INVALID_DATE", "'return_date' must be on or after 'departure_date'.", "return_date")
        adults = _int_param(qs, "adults", 1, 1, MAX_PASSENGERS)
        children = _int_param(qs, "children", 0, 0, MAX_PASSENGERS)
        infants = _int_param(qs, "infants", 0, 0, MAX_PASSENGERS)
        if infants > adults:
            raise ApiError(400, "INVALID_PARAMETER", "Each infant needs an adult: 'infants' must not exceed 'adults'.", "infants")
        if adults + children + infants > MAX_PASSENGERS:
            raise ApiError(400, "INVALID_PARAMETER", f"At most {MAX_PASSENGERS} passengers per search.", "adults")
        cabin = _choice_param(qs, "cabin_class", CABINS, "economy")
        maxc = _int_param(qs, "max_connections", 2, 0, 2)
        sort = _choice_param(qs, "sort", ["price", "duration"], "price")
        limit = _int_param(qs, "limit", 50, 1, 200)
        offers = search(o, d, dep, ret, adults, children, infants, cabin, maxc)
        if sort == "price":
            offers.sort(key=lambda x: (float(x["total_amount"]), x["total_duration_minutes"]))
        else:
            offers.sort(key=lambda x: (x["total_duration_minutes"], float(x["total_amount"])))
        return 200, {"data": offers[:limit], "meta": {
            "count": min(len(offers), limit), "total": len(offers), "currency": CURRENCY,
            "search": {"origin": o, "destination": d, "departure_date": dep.isoformat(),
                       "return_date": ret.isoformat() if ret else None, "adults": adults, "children": children,
                       "infants": infants, "cabin_class": cabin, "max_connections": maxc, "sort": sort}}}
    raise ApiError(404, "NOT_FOUND", f"No endpoint at '{path}'. See GET /v1/docs.")


class Handler(BaseHTTPRequestHandler):
    server_version = "FakeFlightsAPI/1.0"

    def _send(self, status, body):
        if isinstance(body, str):
            data, ctype = body.encode(), "text/plain; charset=utf-8"
        else:
            data, ctype = json.dumps(body, ensure_ascii=False, indent=2).encode(), "application/json; charset=utf-8"
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        try:
            status, body = route(url.path, parse_qs(url.query))
        except ApiError as e:
            status, body = e.status, e.json()
        self._send(status, body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _not_allowed(self):
        e = ApiError(405, "METHOD_NOT_ALLOWED", "This API is read-only: use GET.")
        self._send(405, e.json())

    do_POST = do_PUT = do_PATCH = do_DELETE = _not_allowed


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Fake Flights API on http://127.0.0.1:{port}  (GET /v1/docs for the endpoints; Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
