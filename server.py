"""Fake Flights API: a small, self-contained flight search service.

Standard library only. Run with `python3 server.py [port]` (default 8101).
Results are generated from a seed made of the query, so the same search
always returns the same flights. Nothing is written to disk and no network
calls are made; the server listens on 127.0.0.1 only.
"""

import hashlib
import json
import math
import random
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

DEFAULT_PORT = 8101
CURRENCY = "GBP"
MAX_ADULTS = 9
MAX_DAYS_AHEAD = 365

# code: (name, city, country, lat, lon, time zone)
AIRPORTS = {
    "LHR": ("London Heathrow Airport", "London", "GB", 51.4706, -0.4619, "Europe/London"),
    "LGW": ("London Gatwick Airport", "London", "GB", 51.1481, -0.1903, "Europe/London"),
    "STN": ("London Stansted Airport", "London", "GB", 51.8850, 0.2350, "Europe/London"),
    "LTN": ("London Luton Airport", "London", "GB", 51.8747, -0.3683, "Europe/London"),
    "LCY": ("London City Airport", "London", "GB", 51.5053, 0.0553, "Europe/London"),
    "MAN": ("Manchester Airport", "Manchester", "GB", 53.3537, -2.2750, "Europe/London"),
    "BHX": ("Birmingham Airport", "Birmingham", "GB", 52.4539, -1.7480, "Europe/London"),
    "BRS": ("Bristol Airport", "Bristol", "GB", 51.3827, -2.7191, "Europe/London"),
    "EDI": ("Edinburgh Airport", "Edinburgh", "GB", 55.9500, -3.3725, "Europe/London"),
    "GLA": ("Glasgow Airport", "Glasgow", "GB", 55.8719, -4.4331, "Europe/London"),
    "NCL": ("Newcastle International Airport", "Newcastle", "GB", 55.0375, -1.6917, "Europe/London"),
    "BFS": ("Belfast International Airport", "Belfast", "GB", 54.6575, -6.2158, "Europe/London"),
    "DUB": ("Dublin Airport", "Dublin", "IE", 53.4213, -6.2701, "Europe/Dublin"),
    "CDG": ("Paris Charles de Gaulle Airport", "Paris", "FR", 49.0128, 2.5500, "Europe/Paris"),
    "AMS": ("Amsterdam Airport Schiphol", "Amsterdam", "NL", 52.3086, 4.7639, "Europe/Amsterdam"),
    "FRA": ("Frankfurt Airport", "Frankfurt", "DE", 50.0264, 8.5431, "Europe/Berlin"),
    "MUC": ("Munich Airport", "Munich", "DE", 48.3538, 11.7861, "Europe/Berlin"),
    "BER": ("Berlin Brandenburg Airport", "Berlin", "DE", 52.3622, 13.5007, "Europe/Berlin"),
    "MAD": ("Adolfo Suárez Madrid-Barajas Airport", "Madrid", "ES", 40.4936, -3.5668, "Europe/Madrid"),
    "BCN": ("Josep Tarradellas Barcelona-El Prat Airport", "Barcelona", "ES", 41.2971, 2.0785, "Europe/Madrid"),
    "FCO": ("Rome Fiumicino Airport", "Rome", "IT", 41.8045, 12.2508, "Europe/Rome"),
    "LIS": ("Lisbon Humberto Delgado Airport", "Lisbon", "PT", 38.7813, -9.1359, "Europe/Lisbon"),
    "ZRH": ("Zurich Airport", "Zurich", "CH", 47.4647, 8.5492, "Europe/Zurich"),
    "CPH": ("Copenhagen Airport", "Copenhagen", "DK", 55.6179, 12.6560, "Europe/Copenhagen"),
    "HEL": ("Helsinki Airport", "Helsinki", "FI", 60.3172, 24.9633, "Europe/Helsinki"),
    "IST": ("Istanbul Airport", "Istanbul", "TR", 41.2753, 28.7520, "Europe/Istanbul"),
    "JFK": ("John F. Kennedy International Airport", "New York", "US", 40.6399, -73.7787, "America/New_York"),
    "BOS": ("Boston Logan International Airport", "Boston", "US", 42.3629, -71.0064, "America/New_York"),
    "ORD": ("Chicago O'Hare International Airport", "Chicago", "US", 41.9769, -87.9082, "America/Chicago"),
    "LAX": ("Los Angeles International Airport", "Los Angeles", "US", 33.9425, -118.4080, "America/Los_Angeles"),
    "SFO": ("San Francisco International Airport", "San Francisco", "US", 37.6188, -122.3754, "America/Los_Angeles"),
    "YYZ": ("Toronto Pearson International Airport", "Toronto", "CA", 43.6772, -79.6306, "America/Toronto"),
    "DXB": ("Dubai International Airport", "Dubai", "AE", 25.2528, 55.3644, "Asia/Dubai"),
    "DOH": ("Hamad International Airport", "Doha", "QA", 25.2606, 51.6138, "Asia/Qatar"),
    "SIN": ("Singapore Changi Airport", "Singapore", "SG", 1.3502, 103.9940, "Asia/Singapore"),
    "HKG": ("Hong Kong International Airport", "Hong Kong", "HK", 22.3089, 113.9150, "Asia/Hong_Kong"),
    "HND": ("Tokyo Haneda Airport", "Tokyo", "JP", 35.5523, 139.7800, "Asia/Tokyo"),
    "SYD": ("Sydney Kingsford Smith Airport", "Sydney", "AU", -33.9461, 151.1770, "Australia/Sydney"),
}

# Hubs that connecting flights route through.
HUBS = ["LHR", "CDG", "AMS", "FRA", "MUC", "MAD", "ZRH", "IST", "DXB", "DOH", "JFK", "ORD", "SIN", "HKG", "HEL", "CPH"]

CRUISE_KMH = 830
TAXI_MIN = 30            # taxi, climb and descent added to every flight segment
AIRLINES = [             # fictional carriers: (name, code, price factor)
    ("Aurora Airways", "AU", 1.10), ("Meridian Air", "MR", 1.00), ("Bluecrest", "BQ", 0.82),
    ("Cirrus Atlantic", "CQ", 1.18), ("Solstice Air", "SX", 0.92), ("Kestrel Airlines", "KQ", 0.97),
    ("Lumen Air", "LQ", 0.78), ("Corvid Airways", "CV", 1.05),
]
OFFERS = 24

DOCS = f"""Fake Flights API (v1). JSON in and out. Prices in {CURRENCY}.
Dates are ISO 8601 (YYYY-MM-DD). Times are local to each airport, ISO 8601 with UTC offset.

GET /v1/airports?q=TEXT
    Airports this API knows. q (optional) matches code, name or city, ignoring case.

GET /v1/flights/search?origin=LHR&destination=BCN&depart=YYYY-MM-DD&return=YYYY-MM-DD&adults=2
    Flight offers for the route. origin and destination are airport codes from /v1/airports.
    depart is required; return is optional (leave it out for one way).
    adults is 1 to {MAX_ADULTS} (default 1). Dates from today up to {MAX_DAYS_AHEAD} days ahead.
    Offers come shortest total journey first. Each offer has an outbound leg, a return leg
    (null for one way), segments with flight numbers and layovers, price_per_adult and total_price.

Errors: {{"error": {{"status": 400, "message": "..."}}}} with HTTP status 400 or 404.
The same query always returns the same offers.
"""


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _rng(*parts) -> random.Random:
    seed = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _airport_json(code):
    name, city, country, lat, lon, tz = AIRPORTS[code]
    return {"code": code, "name": name, "city": city, "country": country,
            "latitude": lat, "longitude": lon, "time_zone": tz}


def _tz(code) -> ZoneInfo:
    return ZoneInfo(AIRPORTS[code][5])


def _km(a, b) -> float:
    """Great-circle distance between two airports."""
    la1, lo1, la2, lo2 = map(math.radians, (AIRPORTS[a][3], AIRPORTS[a][4], AIRPORTS[b][3], AIRPORTS[b][4]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _seg_minutes(a, b) -> int:
    """Flight time for one segment; eastbound is quicker with the jet stream."""
    east = ((AIRPORTS[b][4] - AIRPORTS[a][4] + 540) % 360) - 180 > 0
    wind = 0.94 if east else 1.06
    return int(round(_km(a, b) / CRUISE_KMH * 60 * wind + TAXI_MIN, -1) or 40)


def _hubs_for(orig, dest):
    """Hubs that make a sensible stop: the detour is less than 40% extra."""
    direct = _km(orig, dest)
    ok = [h for h in HUBS if h not in (orig, dest) and _km(orig, h) + _km(h, dest) < direct * 1.4 + 300]
    ok.sort(key=lambda h: _km(orig, h) + _km(h, dest))
    return ok[:6] or [h for h in HUBS if h not in (orig, dest)][:3]


def _stops_for(km, rng) -> int:
    if km < 1200:
        weights = [0.75, 0.25, 0.0]
    elif km < 5000:
        weights = [0.5, 0.42, 0.08]
    else:
        weights = [0.35, 0.5, 0.15]
    return rng.choices([0, 1, 2], weights)[0]


def _leg(orig, dest, day, airline, rng, hubs):
    """One leg, departing on `day` in the origin's local time."""
    km = _km(orig, dest)
    stops = _stops_for(km, rng)
    via = []
    for _ in range(12):   # pick stops that don't zig-zag: the whole route at most 25% longer
        via = sorted(rng.sample(hubs, k=min(stops, len(hubs))), key=lambda h: _km(orig, h))
        points = [orig, *via, dest]
        if sum(_km(a, b) for a, b in zip(points, points[1:])) <= km * 1.25 + 200:
            break
    else:
        via = via[:1]
    points = [orig, *via, dest]

    # Departure between 06:00 and 22:55 local, with some late departures on long routes.
    latest = 23 * 60 + 30 if km > 5000 else 22 * 60 + 55
    dep_min = rng.randrange(6 * 60, latest, 5)
    departure = datetime.combine(day, time(dep_min // 60, dep_min % 60), _tz(orig))

    segments, t = [], departure.astimezone(timezone.utc)
    for i, (a, b) in enumerate(zip(points, points[1:])):
        fly = _seg_minutes(a, b)
        arr = t + timedelta(minutes=fly)
        seg = {"flight_number": f"{airline[1]}{rng.randrange(100, 2999)}",
               "origin": a, "destination": b,
               "departure": t.astimezone(_tz(a)).isoformat(),
               "arrival": arr.astimezone(_tz(b)).isoformat(),
               "duration_minutes": fly}
        t = arr
        if i < len(points) - 2:
            layover = rng.randrange(55, 271, 5)
            seg["layover_minutes_after"] = layover
            t += timedelta(minutes=layover)
        segments.append(seg)
    arrival = t.astimezone(_tz(dest))
    return {
        "origin": orig, "destination": dest,
        "departure": departure.isoformat(), "arrival": arrival.isoformat(),
        "duration_minutes": int((t - departure).total_seconds() // 60),
        "stops": len(via), "via": via, "segments": segments,
    }


def search(orig, dest, depart, ret, adults):
    """Offers for the route and dates, shortest total journey first."""
    rng = _rng(orig, dest, depart.isoformat(), ret.isoformat() if ret else "one-way")
    hubs_out, hubs_back = _hubs_for(orig, dest), _hubs_for(dest, orig)
    km = _km(orig, dest)
    key = f"{orig}{dest}{depart:%y%m%d}{ret:%y%m%d}" if ret else f"{orig}{dest}{depart:%y%m%d}"
    offers = []
    for i in range(OFFERS):
        airline = rng.choice(AIRLINES)
        out = _leg(orig, dest, depart, airline, rng, hubs_out)
        back = _leg(dest, orig, ret, airline, rng, hubs_back) if ret else None
        # Fare per adult: grows with distance, cheaper with stops, dearer for direct
        # flights at popular times. A one-way fare is 60% of a return.
        stops = out["stops"] + (back["stops"] if back else 0)
        price = (55 + 0.083 * km) * airline[2] * rng.uniform(0.85, 1.3) * (1 - 0.11 * stops)
        if not ret:
            price *= 0.6
        if out["stops"] == 0 and 7 <= datetime.fromisoformat(out["departure"]).hour <= 10:
            price *= 1.12
        price_pp = int(round(price))
        offers.append({
            "id": f"{key}-{airline[1]}{i:02d}",
            "airline": {"name": airline[0], "code": airline[1]},
            "outbound": out, "return": back,
            "total_duration_minutes": out["duration_minutes"] + (back["duration_minutes"] if back else 0),
            "price_per_adult": price_pp, "total_price": price_pp * adults, "currency": CURRENCY,
        })
    offers.sort(key=lambda o: (o["total_duration_minutes"], o["price_per_adult"]))
    return offers


# ----- request parsing -----

def _one(qs, name, required=False):
    v = qs.get(name, [""])[0].strip()
    if required and not v:
        raise ApiError(400, f"Missing required parameter '{name}'.")
    return v


def _airport(qs, name):
    code = _one(qs, name, required=True).upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ApiError(400, f"'{name}' must be a three-letter airport code, for example LHR.")
    if code not in AIRPORTS:
        raise ApiError(404, f"Unknown airport '{code}'. See GET /v1/airports for the airports this API knows.")
    return code


def _date(qs, name, required=False):
    v = _one(qs, name, required)
    if not v:
        return None
    try:
        d = date.fromisoformat(v)
    except ValueError:
        raise ApiError(400, f"'{name}' must be a date in the form YYYY-MM-DD, got '{v}'.")
    today = date.today()
    if d < today:
        raise ApiError(400, f"'{name}' is in the past ({v}).")
    if d > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ApiError(400, f"'{name}' is more than {MAX_DAYS_AHEAD} days ahead ({v}).")
    return d


def _int(qs, name, default, lo, hi):
    v = _one(qs, name)
    if not v:
        return default
    if not re.fullmatch(r"\d+", v) or not lo <= int(v) <= hi:
        raise ApiError(400, f"'{name}' must be a whole number from {lo} to {hi}, got '{v}'.")
    return int(v)


def route(path, qs):
    """Return (status, body) for a GET request. body is a dict, or a str for plain text."""
    path = path.rstrip("/") or "/"
    if path in ("/", "/v1", "/v1/docs"):
        return 200, DOCS
    if path == "/v1/airports":
        q = _one(qs, "q").lower()
        found = [_airport_json(c) for c, a in AIRPORTS.items()
                 if not q or q in c.lower() or q in a[0].lower() or q in a[1].lower()]
        return 200, {"airports": found}
    if path == "/v1/flights/search":
        orig, dest = _airport(qs, "origin"), _airport(qs, "destination")
        if orig == dest:
            raise ApiError(400, "'origin' and 'destination' must be different airports.")
        depart = _date(qs, "depart", required=True)
        ret = _date(qs, "return")
        if ret and ret < depart:
            raise ApiError(400, "'return' must be on or after 'depart'.")
        adults = _int(qs, "adults", 1, 1, MAX_ADULTS)
        offers = search(orig, dest, depart, ret, adults)
        return 200, {
            "query": {"origin": orig, "destination": dest, "depart": depart.isoformat(),
                      "return": ret.isoformat() if ret else None, "adults": adults},
            "currency": CURRENCY, "offers": offers,
        }
    raise ApiError(404, f"No endpoint at '{path}'. See GET /v1/docs.")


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
            status, body = e.status, {"error": {"status": e.status, "message": e.message}}
        self._send(status, body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _not_allowed(self):
        self._send(405, {"error": {"status": 405, "message": "This API is read-only: use GET."}})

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
