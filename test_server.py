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
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        server.Handler.log_message = lambda *a: None
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.depart = (date.today() + timedelta(days=60)).isoformat()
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

    def search(self, extra=""):
        return self.get(f"/v1/flights/search?origin=LHR&destination=BCN&depart={self.depart}&return={self.ret}{extra}")

    def test_search_is_valid(self):
        status, body = self.search("&adults=3")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["offers"]), server.OFFERS)
        for o in body["offers"]:
            self.assertEqual(o["total_price"], o["price_per_adult"] * 3)
            for leg in (o["outbound"], o["return"]):
                self.assertEqual(leg["stops"], len(leg["segments"]) - 1)
                dep, arr = datetime.fromisoformat(leg["departure"]), datetime.fromisoformat(leg["arrival"])
                self.assertEqual((arr - dep).total_seconds() // 60, leg["duration_minutes"])
                self.assertEqual(leg["segments"][0]["departure"], leg["departure"])
                self.assertEqual(leg["segments"][-1]["arrival"], leg["arrival"])
            self.assertEqual(o["outbound"]["departure"][:10], self.depart)
        self.assertEqual(len({o["id"] for o in body["offers"]}), server.OFFERS)

    def test_deterministic(self):
        self.assertEqual(self.search(), self.search())

    def test_one_way(self):
        status, body = self.get(f"/v1/flights/search?origin=MAN&destination=HND&depart={self.depart}")
        self.assertEqual(status, 200)
        self.assertIsNone(body["offers"][0]["return"])

    def test_bad_input(self):
        status, body = self.get("/v1/flights/search?origin=LHR&destination=BCN&depart=12-06-2027")
        self.assertEqual(status, 400)
        self.assertIn("YYYY-MM-DD", body["error"]["message"])
        self.assertEqual(self.get(f"/v1/flights/search?origin=LHR&destination=XXX&depart={self.depart}")[0], 404)
        self.assertEqual(self.search("&adults=0")[0], 400)

    def test_airports(self):
        status, body = self.get("/v1/airports?q=london")
        self.assertEqual(status, 200)
        self.assertEqual({a["code"] for a in body["airports"]}, {"LHR", "LGW", "STN", "LTN", "LCY"})


if __name__ == "__main__":
    unittest.main()
