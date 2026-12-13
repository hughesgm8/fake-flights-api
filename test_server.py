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


if __name__ == "__main__":
    unittest.main()
