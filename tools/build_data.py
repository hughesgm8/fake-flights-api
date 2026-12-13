"""Rebuild data/airports.csv from the open datasets. Not needed to run the server.

    python3 tools/build_data.py OURAIRPORTS_airports.csv GEONAMES_cities15000.txt AIRPORTSDATA_airports.csv

Sources (downloaded 2026-12-13):
- OurAirports airports.csv, https://github.com/davidmegginson/ourairports-data (public domain).
- airportsdata airports.csv, https://github.com/mborsetti/airportsdata (MIT), for each
  airport's time zone.
- GeoNames cities15000.txt, https://download.geonames.org/export/dump/ (CC BY 4.0): the
  time zone of the nearest city, for the few airports airportsdata lacks.

Keeps airports with an IATA code and scheduled airline service, of type
large_airport, medium_airport or small_airport.
"""

import csv
import math
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

SIZES = {"large_airport": "large", "medium_airport": "medium", "small_airport": "small"}


def fold(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(ch)).strip()


def km(la1, lo1, la2, lo2):
    la1, lo1, la2, lo2 = map(math.radians, (la1, lo1, la2, lo2))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def main(airports_path, cities_path, airportsdata_path):
    tzs = {r["iata"]: r["tz"] for r in csv.DictReader(open(airportsdata_path, encoding="utf-8")) if r["iata"] and r["tz"]}
    cities = defaultdict(list)   # country: [(lat, lon, tz, name, population)]
    for row in csv.reader(open(cities_path, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        cities[row[8]].append((float(row[4]), float(row[5]), row[17], row[1], int(row[14] or 0)))
    out, seen = [], set()
    for a in csv.DictReader(open(airports_path, encoding="utf-8")):
        code = a["iata_code"].strip().upper()
        if len(code) != 3 or a["scheduled_service"] != "yes" or a["type"] not in SIZES or code in seen:
            continue
        lat, lon = float(a["latitude_deg"]), float(a["longitude_deg"])
        near = cities.get(a["iso_country"]) or [c for cs in cities.values() for c in cs]
        tz = tzs.get(code) or min(near, key=lambda c: km(lat, lon, c[0], c[1]))[2]
        # The city an airport serves, from the cities within 50 km: a city of 2 million or more
        # (Luton serves London); else the city the airport's municipality names (Liverpool's airport
        # serves Liverpool, not Manchester) unless it is a suburb under a quarter of the largest's size;
        # else the largest.
        served = sorted((c for c in near if km(lat, lon, c[0], c[1]) <= 50), key=lambda c: -c[4])
        town = fold(a["municipality"].split(",")[0])
        named = [c for c in served if fold(c[3]) == town and c[4] * 4 >= served[0][4]]   # not a small suburb
        if served and served[0][4] >= 2_000_000:
            city = served[0][3]
        elif named or served:
            city = (named or served)[0][3]
        else:
            city = a["municipality"]
        seen.add(code)
        out.append([code, a["icao_code"] or a["gps_code"], a["name"], city, a["municipality"], a["iso_country"],
                    a["iso_region"], a["continent"], f"{lat:.4f}", f"{lon:.4f}", SIZES[a["type"]], tz,
                    a["keywords"][:120]])
    out.sort()
    dest = Path(__file__).resolve().parent.parent / "data" / "airports.csv"
    dest.parent.mkdir(exist_ok=True)
    with open(dest, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iata_code", "icao_code", "name", "city_name", "municipality", "country_code", "region_code", "continent",
                    "latitude", "longitude", "size", "time_zone", "keywords"])
        w.writerows(out)
    print(f"{len(out)} airports written to {dest}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
