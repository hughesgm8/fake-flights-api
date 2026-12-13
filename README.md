# Fake Flights API

A flight search API that runs on your own machine, for prototypes and studies
that need flight data without a real supplier.

**Real:** the airports. There are 4,008 airports with scheduled airline service
worldwide, with their codes, names, cities, coordinates and time zones.
Distances, flight times, time zones and daylight saving all follow from them.

**Generated:** the airlines and everything they sell. 34 fictional airlines fly
from real hub airports, in three fictional alliances, alongside five fictional low-cost
carriers with real base airports. Each route has a timetable that repeats week
to week, with stable flight numbers. Connections are built through hubs with
real connecting times. Fares depend on distance, day of week, season, time of
day and seats left, and come in fare brands with different bags and change
rules.

The same query always returns the same offers.

- Python 3.9 or later, standard library only. Nothing to install.
- Listens on `127.0.0.1` only. Makes no network calls and writes nothing to disk.
- Read-only: there is search, but no booking.

The response shapes follow real flight APIs, in a simplified form:
[Duffel](https://duffel.com/docs/api/offers) (offers, slices, segments, fare
brands, conditions) and [Amadeus Flight Offers Search](https://github.com/amadeus4dev/amadeus-open-api-specification)
(query parameters, error format, bookable seats).

## Run it

```bash
python3 server.py          # http://127.0.0.1:8101
python3 server.py 9000     # another port
```

Self-check: `python3 test_server.py`.

## Conventions

- Base URL `http://127.0.0.1:8101`. All endpoints are `GET`, under `/v1/`.
- `GET /` and `GET /v1/docs` return a plain-text summary of the endpoints.
- A list comes as `{"data": [...], "meta": {...}}` and a single item as `{"data": {...}}`.
- Money is pounds sterling (`GBP`), given as decimal strings such as `"123.45"`, as real flight APIs do. Parse them before doing arithmetic.
- Dates are `YYYY-MM-DD`. Times are local to the airport, ISO 8601 with UTC offset (`2027-05-14T10:20:00+01:00`). A flight can arrive on a later local date than it left.
- Durations are given twice: ISO 8601 (`"PT2H20M"`) and whole minutes (`duration_minutes`).
- Search dates run from today to 330 days ahead. The error for a later date names the last allowed date.
- CORS is open (`Access-Control-Allow-Origin: *`), so a web page can call the API directly.
- Errors come as a list, with HTTP status 400 (bad input) or 404 (unknown airport or path):

```bash
curl "http://127.0.0.1:8101/v1/flights/search?origin=MAN&destination=OPO&departure_date=2027-05-14&return_date=2027-05-10"
# HTTP 400
```

```json
{
  "errors": [
    {
      "status": 400,
      "code": "INVALID_DATE",
      "title": "Bad request",
      "detail": "'return_date' must be on or after 'departure_date'.",
      "source": {
        "parameter": "return_date"
      }
    }
  ]
}
```

## `GET /v1/airports`

Search the airports. Exact code matches come first, then airports whose city
matches, then larger airports.

| Parameter | Required | Meaning |
|---|---|---|
| `q` | no | Text matched against the code, name, city and alternative names. Case and accents are ignored (`krakow` finds Kraków). |
| `city` | no | The served city, matched exactly (case and accents ignored): `city=London&country_code=GB` gives LCY, LGW, LHR, LTN and STN (without `country_code` it adds London, Ontario). |
| `country_code` | no | ISO 3166 two-letter code, for example `PT`. |
| `size` | no | `large`, `medium`, `small` or `any` (default). |
| `limit` | no | 1 to 500. Default 20. |

`city_name` is the city the airport serves, from the cities within 50 km: a
city of 2 million or more if there is one (Gatwick and Luton serve London), else
the city its municipality names (Liverpool's airport serves Liverpool), else the
largest. `municipality` gives the town it sits in. A `q` search also matches
alternative names, so `q=london` finds Londonderry too: use `city` to get only
one city's airports.

```bash
curl "http://127.0.0.1:8101/v1/airports?q=porto&limit=1"
```

```json
{
  "data": [
    {
      "iata_code": "OPO",
      "icao_code": "LPPR",
      "name": "Francisco de Sá Carneiro Airport",
      "city_name": "Porto",
      "municipality": "Porto",
      "country_code": "PT",
      "region_code": "PT-13",
      "latitude": 41.2481,
      "longitude": -8.6814,
      "size": "large",
      "time_zone": "Europe/Lisbon"
    }
  ],
  "meta": {
    "count": 1,
    "total": 15
  }
}
```

`GET /v1/airports/{iata_code}` returns one airport, for example `/v1/airports/OPO`.

## `GET /v1/airlines`

The fictional airlines, with their hubs, alliance (`null` for low-cost
carriers) and the continents they fly within.

## `GET /v1/flights/search`

Offers for a route on given dates, as a return trip or one way.

| Parameter | Required | Meaning |
|---|---|---|
| `origin`, `destination` | yes | IATA airport codes from `/v1/airports`. City codes such as `LON` or `NYC` are not accepted: the 404 lists the city's airports, so search each one. |
| `departure_date` | yes | Local date of the outbound flight. |
| `return_date` | no | Local date of the return flight, on or after `departure_date`. Leave it out for one way. |
| `adults` | no | 1 to 9. Default 1. |
| `children` | no | Aged 2 to 11, 0 to 9. Default 0. |
| `infants` | no | Under 2, on an adult's lap; no more than `adults`. Default 0. Everyone together: at most 9. |
| `cabin_class` | no | `economy` (default), `premium_economy`, `business` or `first`. On a journey where a short flight lacks that cabin, that segment's `cabin_class` shows the cabin actually flown. |
| `max_connections` | no | 0 (non-stop only), 1 or 2 (default), in each direction. |
| `sort` | no | `price` (default, cheapest first) or `duration` (fastest first). |
| `limit` | no | 1 to 200. Default 50. `meta.total` says how many offers there were. |

An empty `data` list means there are no flights on that route and date. Small
airports often fly only on some days of the week.

Each offer is one way of making the whole trip, at one fare brand:

| Field | Meaning |
|---|---|
| `id` | Unique, stable for the same query. |
| `owner` | The airline selling the trip (`iata_code`, `name`). Connecting segments can be flown by an alliance partner. |
| `cabin_class`, `fare_brand_name` | For example `economy` with `Economy Light`, `Economy Standard` or `Economy Flex`. Low-cost carriers sell `Basic`, `Regular` and `Plus`. |
| `total_amount` | `base_amount` plus `tax_amount`, for all passengers. |
| `passengers` | Price per passenger type: `adult`, `child`, `infant_without_seat`, each with `quantity` and amounts each. |
| `seats_available` | Seats left at this fare, 1 to 9 (9 means 9 or more). Always at least `adults` plus `children`: fares without a seat for everyone are left out. |
| `baggage_per_passenger` | `carry_on` and `checked` bag counts, and `checked_weight_kg`. |
| `conditions` | `change_before_departure` and `refund_before_departure`: `allowed` and a `penalty_amount`. |
| `total_emissions_kg` | Estimated CO2 for all passengers with seats. |
| `total_duration_minutes` | Both directions added together. |
| `slices` | One per direction. Each has origin, destination, `departing_at`, `arriving_at`, `duration`, `stops`, `via` and `segments`. |

A segment is one flight: `flight_number`, `marketing_carrier`,
`operating_carrier`, `aircraft`, `origin`, `destination`, local `departing_at`
and `arriving_at`, `duration`, `distance_km`, `cabin_class` and, when another
flight follows, `layover_minutes_after`.

Example: two adults, Manchester to Porto, Friday to Monday. This is the
cheapest offer, one stop each way (the full response has 111):

```bash
curl "http://127.0.0.1:8101/v1/flights/search?origin=MAN&destination=OPO&departure_date=2027-05-14&return_date=2027-05-17&adults=2&limit=1"
```

```json
{
  "data": [
    {
      "id": "off_7ad81e63cf88a7a27628",
      "owner": {
        "iata_code": "CQ",
        "name": "Cormorant Air"
      },
      "cabin_class": "economy",
      "fare_brand_name": "Economy Light",
      "total_amount": "430.28",
      "base_amount": "338.00",
      "tax_amount": "92.28",
      "total_currency": "GBP",
      "passengers": [
        {
          "passenger_type": "adult",
          "quantity": 2,
          "base_amount_each": "169.00",
          "tax_amount_each": "46.14",
          "total_amount_each": "215.14"
        }
      ],
      "seats_available": 7,
      "baggage_per_passenger": {
        "carry_on": 1,
        "checked": 0,
        "checked_weight_kg": null
      },
      "conditions": {
        "change_before_departure": {
          "allowed": false,
          "penalty_amount": null,
          "penalty_currency": null
        },
        "refund_before_departure": {
          "allowed": false,
          "penalty_amount": null,
          "penalty_currency": null
        }
      },
      "total_emissions_kg": "546",
      "total_duration_minutes": 965,
      "slices": [
        {
          "origin": {
            "iata_code": "MAN",
            "name": "Manchester Airport",
            "city_name": "Manchester",
            "country_code": "GB",
            "time_zone": "Europe/London"
          },
          "destination": {
            "iata_code": "OPO",
            "name": "Francisco de Sá Carneiro Airport",
            "city_name": "Porto",
            "country_code": "PT",
            "time_zone": "Europe/Lisbon"
          },
          "departing_at": "2027-05-14T10:20:00+01:00",
          "arriving_at": "2027-05-14T18:35:00+01:00",
          "duration": "PT8H15M",
          "duration_minutes": 495,
          "stops": 1,
          "via": [
            "CDG"
          ],
          "segments": [
            {
              "marketing_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "operating_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "flight_number": "CQ2783",
              "aircraft": {
                "iata_code": "223",
                "name": "Airbus A220-300"
              },
              "origin": "MAN",
              "destination": "CDG",
              "departing_at": "2027-05-14T10:20:00+01:00",
              "arriving_at": "2027-05-14T12:30:00+02:00",
              "duration": "PT1H10M",
              "duration_minutes": 70,
              "distance_km": 588,
              "cabin_class": "economy",
              "layover_minutes_after": 300
            },
            {
              "marketing_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "operating_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "flight_number": "CQ550",
              "aircraft": {
                "iata_code": "7M8",
                "name": "Boeing 737 MAX 8"
              },
              "origin": "CDG",
              "destination": "OPO",
              "departing_at": "2027-05-14T17:30:00+02:00",
              "arriving_at": "2027-05-14T18:35:00+01:00",
              "duration": "PT2H5M",
              "duration_minutes": 125,
              "distance_km": 1231,
              "cabin_class": "economy"
            }
          ]
        },
        {
          "origin": {
            "iata_code": "OPO",
            "name": "Francisco de Sá Carneiro Airport",
            "city_name": "Porto",
            "country_code": "PT",
            "time_zone": "Europe/Lisbon"
          },
          "destination": {
            "iata_code": "MAN",
            "name": "Manchester Airport",
            "city_name": "Manchester",
            "country_code": "GB",
            "time_zone": "Europe/London"
          },
          "departing_at": "2027-05-17T13:05:00+01:00",
          "arriving_at": "2027-05-17T20:55:00+01:00",
          "duration": "PT7H50M",
          "duration_minutes": 470,
          "stops": 1,
          "via": [
            "CDG"
          ],
          "segments": [
            {
              "marketing_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "operating_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "flight_number": "CQ2126",
              "aircraft": {
                "iata_code": "7M8",
                "name": "Boeing 737 MAX 8"
              },
              "origin": "OPO",
              "destination": "CDG",
              "departing_at": "2027-05-17T13:05:00+01:00",
              "arriving_at": "2027-05-17T16:00:00+02:00",
              "duration": "PT1H55M",
              "duration_minutes": 115,
              "distance_km": 1231,
              "cabin_class": "economy",
              "layover_minutes_after": 280
            },
            {
              "marketing_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "operating_carrier": {
                "iata_code": "CQ",
                "name": "Cormorant Air"
              },
              "flight_number": "CQ1627",
              "aircraft": {
                "iata_code": "223",
                "name": "Airbus A220-300"
              },
              "origin": "CDG",
              "destination": "MAN",
              "departing_at": "2027-05-17T20:40:00+02:00",
              "arriving_at": "2027-05-17T20:55:00+01:00",
              "duration": "PT1H15M",
              "duration_minutes": 75,
              "distance_km": 588,
              "cabin_class": "economy"
            }
          ]
        }
      ]
    }
  ],
  "meta": {
    "count": 1,
    "total": 111,
    "currency": "GBP",
    "search": {
      "origin": "MAN",
      "destination": "OPO",
      "departure_date": "2027-05-14",
      "return_date": "2027-05-17",
      "adults": 2,
      "children": 0,
      "infants": 0,
      "cabin_class": "economy",
      "max_connections": 2,
      "sort": "price"
    }
  }
}
```

## Data and licences

- Airports from [OurAirports](https://ourairports.com/data/) (public domain), filtered to airports with an IATA code and scheduled service. Time zones are from [airportsdata](https://github.com/mborsetti/airportsdata) (MIT). The city each airport serves comes from [GeoNames](https://www.geonames.org/) (CC BY 4.0).
- `tools/build_data.py` rebuilds `data/airports.csv` from those files. The server never needs them.
- Airlines, flight numbers, schedules, aircraft assignments, fares, taxes and seat counts are invented. Any resemblance to a real airline's code or timetable is coincidental.
