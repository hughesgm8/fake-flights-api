"""Self-check: python3 test_server.py. Starts the server on a free port and queries it."""

import json
import threading
import unittest
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import urlopen

import server


class FlightsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.Handler.log_message = lambda *a: None
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.dep = (date.today() + timedelta(days=60)).isoformat()
        cls.ret = (date.today() + timedelta(days=64)).isoformat()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def get(self, path):
        try:
            with urlopen(self.base + path) as r:
                return r.status, json.loads(r.read())
        except HTTPError as e:
            return e.code, json.loads(e.read())

    def search(self, extra="", route="origin=EDI&destination=KRK"):
        return self.get(f"/v1/flights/search?{route}&departure_date={self.dep}&return_date={self.ret}{extra}")

    def test_search_is_consistent(self):
        status, body = self.search("&adults=2&children=1&infants=1&limit=200")
        self.assertEqual(status, 200)
        self.assertTrue(body["data"])
        prices = [float(o["total_amount"]) for o in body["data"]]
        self.assertEqual(prices, sorted(prices))
        for o in body["data"]:
            self.assertAlmostEqual(float(o["total_amount"]), float(o["base_amount"]) + float(o["tax_amount"]), places=2)
            each = sum(float(p["total_amount_each"]) * p["quantity"] for p in o["passengers"])
            self.assertAlmostEqual(each, float(o["total_amount"]), places=1)
            for sl, (a, b) in zip(o["slices"], [("EDI", "KRK"), ("KRK", "EDI")]):
                segs = sl["segments"]
                self.assertEqual((segs[0]["origin"], segs[-1]["destination"]), (a, b))
                self.assertEqual(sl["stops"], len(segs) - 1)
                for s1, s2 in zip(segs, segs[1:]):
                    self.assertEqual(s1["destination"], s2["origin"])
                    gap = datetime.fromisoformat(s2["departing_at"]) - datetime.fromisoformat(s1["arriving_at"])
                    self.assertEqual(gap.total_seconds() // 60, s1["layover_minutes_after"])
                    self.assertGreaterEqual(s1["layover_minutes_after"], 60)
                span = datetime.fromisoformat(sl["arriving_at"]) - datetime.fromisoformat(sl["departing_at"])
                self.assertEqual(span.total_seconds() // 60, sl["duration_minutes"])
            self.assertEqual(o["slices"][0]["departing_at"][:10], self.dep)
        self.assertEqual(len({o["id"] for o in body["data"]}), len(body["data"]))

    def test_deterministic(self):
        self.assertEqual(self.search(), self.search())

    def test_one_way_and_cabin(self):
        status, body = self.get(f"/v1/flights/search?origin=LHR&destination=SIN&departure_date={self.dep}&cabin_class=business")
        self.assertEqual(status, 200)
        self.assertTrue(body["data"])
        for o in body["data"]:
            self.assertEqual(len(o["slices"]), 1)
            self.assertIn("business", [s["cabin_class"] for s in o["slices"][0]["segments"]])

    def test_bad_input(self):
        status, body = self.search(route="origin=EDI&destination=KRK&departure_date=11-02-2027")
        self.assertEqual(status, 400)
        self.assertEqual(body["errors"][0]["source"]["parameter"], "departure_date")
        self.assertEqual(self.search(route="origin=EDI&destination=ZZZ")[0], 404)
        self.assertEqual(self.search("&adults=2&infants=3")[0], 400)
        self.assertEqual(self.search("&cabin_class=luxury")[0], 400)

    def test_airports(self):
        status, body = self.get("/v1/airports?q=krakow")
        self.assertEqual(status, 200)
        self.assertEqual(body["data"][0]["iata_code"], "KRK")
        self.assertEqual(self.get("/v1/airports/lhr")[1]["data"]["city_name"], "London")

    def test_trial_fixes(self):
        # Every offer has a seat for each adult and child.
        _, body = self.search("&adults=5&children=2&infants=1&limit=200", "origin=MAN&destination=BCN")
        self.assertTrue(body["data"])
        self.assertTrue(all(o["seats_available"] >= 7 for o in body["data"]))
        # City codes get a 404 that lists the city's airports.
        status, body = self.search("", "origin=LON&destination=BCN")
        self.assertEqual(status, 404)
        self.assertIn("LHR", body["errors"][0]["detail"])
        # city= filters exactly; airports serve the right city.
        _, body = self.get("/v1/airports?city=london&country_code=GB")
        self.assertEqual({a["iata_code"] for a in body["data"]} - {"LCY", "LGW", "LHR", "LTN", "STN"}, set())
        self.assertIn("LHR", {a["iata_code"] for a in body["data"]})
        self.assertEqual(self.get("/v1/airports/LPL")[1]["data"]["city_name"], "Liverpool")
        self.assertEqual(self.get("/v1/airports/AMS")[1]["data"]["city_name"], "Amsterdam")
        # The too-far error names the last allowed date.
        last = date.today() + timedelta(days=server.MAX_DAYS_AHEAD)
        _, body = self.get(f"/v1/flights/search?origin=MAN&destination=BCN&departure_date={last + timedelta(days=1)}")
        self.assertIn(last.isoformat(), body["errors"][0]["detail"])

    def test_trial_2_fixes(self):
        status, body = self.search("&child_ages=13")
        self.assertEqual((status, body["errors"][0]["code"]), (400, "UNKNOWN_PARAMETER"))
        _, body = self.get("/v1/airports?city=New+York&country_code=US")
        self.assertIn("New York City", body["meta"]["note"])
        # No short feeder hops and no doubling back on short trips.
        _, body = self.search("&limit=200", "origin=BRS&destination=NAP")
        for o in body["data"]:
            self.assertNotIn("MAN", [seg["destination"] for sl in o["slices"] for seg in sl["segments"]][:-1])
            for sl in o["slices"]:
                self.assertLessEqual(sl["stops"], 1)

    def test_trial_3_fixes(self):
        status, body = self.search("&limit=1&limit=2")
        self.assertEqual((status, body["errors"][0]["code"]), (400, "DUPLICATE_PARAMETER"))
        # Itami is domestic: abroad only by way of another Japanese airport.
        _, body = self.search("&limit=200", "origin=ITM&destination=LHR")
        for o in body["data"]:
            self.assertEqual(server.AIRPORTS[o["slices"][0]["segments"][0]["destination"]]["country_code"], "JP")
        # No first hop away from the destination (Singapore to Tokyo via Jakarta).
        _, body = self.search("&limit=200", "origin=SIN&destination=HND")
        self.assertNotIn("CGK", {v for o in body["data"] for sl in o["slices"] for v in sl["via"]})
        # Long-haul business costs several times economy.
        _, eco = self.search("&sort=price", "origin=LHR&destination=HND")
        _, biz = self.search("&sort=price&cabin_class=business", "origin=LHR&destination=HND")
        self.assertGreater(float(biz["data"][0]["total_amount"]), 4 * float(eco["data"][0]["total_amount"]))

    def test_trial_4_fixes(self):
        # Holiday airports get non-stops from big regional airports; Portimao has no scheduled flights.
        _, body = self.search("&max_connections=0", "origin=GLA&destination=PMI")
        self.assertTrue(body["data"])
        _, body = self.search("", "origin=EDI&destination=PRM")
        self.assertEqual(body["data"], [])
        # Low-cost carriers charge children the adult fare.
        _, body = self.search("&adults=2&children=1&max_connections=0&limit=200", "origin=BHX&destination=FAO")
        for o in body["data"]:
            if o["owner"]["iata_code"] in ("BQ", "LQ", "KQ"):
                each = {p["passenger_type"]: p["base_amount_each"] for p in o["passengers"]}
                self.assertEqual(each["adult"], each["child"])


if __name__ == "__main__":
    unittest.main()
