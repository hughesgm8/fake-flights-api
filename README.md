# Fake Flights API

A small flight search API that runs on your own machine. It is not connected to
any airline: the flights are generated, but they follow real geography (real
airports, distances, time zones and connecting hubs), so they behave like a
real search. The same query always returns the same offers.

- Python 3.9 or later, standard library only. Nothing to install.
- Listens on `127.0.0.1` only. Makes no outbound network calls and writes nothing to disk.
- Read-only: there is search, but no booking.

## Run it

```bash
python3 server.py          # http://127.0.0.1:8101
python3 server.py 9000     # another port
```

Self-check: `python3 test_server.py`.

## Conventions

- Base URL `http://127.0.0.1:8101`. All endpoints are `GET` and versioned under `/v1/`.
- Responses are JSON (`application/json; charset=utf-8`). `GET /` and `GET /v1/docs` return a plain-text summary.
- Prices are whole pounds sterling (`GBP`).
- Dates are ISO 8601 `YYYY-MM-DD`. Times are ISO 8601 in the local time of the airport, with its UTC offset (`2027-03-13T00:45:00+01:00`). Durations are in minutes.
- Search dates must be from today up to 365 days ahead.
- CORS is open (`Access-Control-Allow-Origin: *`), so a browser page can call it directly.
- Errors use one shape, with HTTP status 400 (bad input) or 404 (unknown airport or path):

```json
{
  "error": {
    "status": 400,
    "message": "'return' must be on or after 'depart'."
  }
}
```

## `GET /v1/airports`

The airports this API knows: the main airports of London, Paris, Barcelona,
Amsterdam, Berlin, Rome, Lisbon, New York, Dubai, Tokyo, Singapore and Edinburgh,
the common UK origins (Manchester, Birmingham, Bristol, Glasgow and others), and
the hubs connections route through. Any other code returns 404.

| Parameter | Required | Meaning |
|---|---|---|
| `q` | no | Text to match against the code, name or city, ignoring case. Leave it out for all airports. |

```bash
curl "http://127.0.0.1:8101/v1/airports?q=manchester"
```

```json
{
  "airports": [
    {
      "code": "MAN",
      "name": "Manchester Airport",
      "city": "Manchester",
      "country": "GB",
      "latitude": 53.3537,
      "longitude": -2.275,
      "time_zone": "Europe/London"
    }
  ]
}
```

## `GET /v1/flights/search`

Flight offers for a route, as a return trip or one way. Each offer is one
airline for both legs. Offers come shortest total journey first (then
cheapest); there are always 24.

| Parameter | Required | Meaning |
|---|---|---|
| `origin` | yes | Airport code from `/v1/airports`, for example `LHR`. |
| `destination` | yes | Airport code, different from `origin`. |
| `depart` | yes | Date of the outbound flight, `YYYY-MM-DD`, in the origin's local time. |
| `return` | no | Date of the return flight, on or after `depart`. Leave it out for one way. |
| `adults` | no | 1 to 9. Default 1. |

Fields of an offer:

| Field | Meaning |
|---|---|
| `id` | Unique for the query, for example `MANBCN270312270315-BQ23`. |
| `airline` | `{ "name", "code" }`. |
| `outbound`, `return` | A leg (below). `return` is `null` for one way. |
| `total_duration_minutes` | Outbound plus return duration. |
| `price_per_adult` | Fare per adult for the whole trip, in GBP. |
| `total_price` | `price_per_adult` times `adults`. |

Fields of a leg: `origin`, `destination`, `departure`, `arrival` (local times
with offset; the arrival can be the next day), `duration_minutes` (door to door,
layovers included), `stops`, `via` (airport codes of the stops) and `segments`.
Each segment has `flight_number`, `origin`, `destination`, `departure`,
`arrival`, `duration_minutes` and, when a connection follows it,
`layover_minutes_after`.

```bash
curl "http://127.0.0.1:8101/v1/flights/search?origin=MAN&destination=BCN&depart=2027-03-12&return=2027-03-15&adults=4"
```

Response, shortened to the first of the 24 offers:

```json
{
  "query": {
    "origin": "MAN",
    "destination": "BCN",
    "depart": "2027-03-12",
    "return": "2027-03-15",
    "adults": 4
  },
  "currency": "GBP",
  "offers": [
    {
      "id": "MANBCN270312270315-BQ23",
      "airline": {
        "name": "Bluecrest",
        "code": "BQ"
      },
      "outbound": {
        "origin": "MAN",
        "destination": "BCN",
        "departure": "2027-03-12T21:45:00+00:00",
        "arrival": "2027-03-13T00:45:00+01:00",
        "duration_minutes": 120,
        "stops": 0,
        "via": [],
        "segments": [
          {
            "flight_number": "BQ316",
            "origin": "MAN",
            "destination": "BCN",
            "departure": "2027-03-12T21:45:00+00:00",
            "arrival": "2027-03-13T00:45:00+01:00",
            "duration_minutes": 120
          }
        ]
      },
      "return": {
        "origin": "BCN",
        "destination": "MAN",
        "departure": "2027-03-15T09:15:00+01:00",
        "arrival": "2027-03-15T10:35:00+00:00",
        "duration_minutes": 140,
        "stops": 0,
        "via": [],
        "segments": [
          {
            "flight_number": "BQ2665",
            "origin": "BCN",
            "destination": "MAN",
            "departure": "2027-03-15T09:15:00+01:00",
            "arrival": "2027-03-15T10:35:00+00:00",
            "duration_minutes": 140
          }
        ]
      },
      "total_duration_minutes": 260,
      "price_per_adult": 125,
      "total_price": 500,
      "currency": "GBP"
    }
  ]
}
```

A connecting leg has more than one segment, for example `"stops": 1, "via": ["FRA"]`,
with `"layover_minutes_after": 145` on the first segment.

Errors:

```bash
curl "http://127.0.0.1:8101/v1/flights/search?origin=LHR&destination=BCN&depart=2027-03-12&return=2027-03-10"
# 400 {"error": {"status": 400, "message": "'return' must be on or after 'depart'."}}
curl "http://127.0.0.1:8101/v1/flights/search?origin=LHR&destination=ZZZ&depart=2027-03-12"
# 404 {"error": {"status": 404, "message": "Unknown airport 'ZZZ'. See GET /v1/airports for the airports this API knows."}}
```
