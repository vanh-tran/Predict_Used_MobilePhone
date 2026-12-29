"""Offline tests: python -m unittest discover -s tests"""

import copy
import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from g17 import chotot, score, server

FIXTURE = Path(__file__).parent / "fixtures" / "ad-136680382.json"
AD_ID = "136680382"
DATE = "2026-12-29"


def fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def set_param(data, key, value):
    data["parameters"] = [p for p in data["parameters"] if p["id"] != key]
    if value is not None:
        data["parameters"].append({"id": key, "value": value})
    return data


def fake_fetch(list_id):
    if str(list_id) == AD_ID:
        return fixture()
    raise OSError("ad removed")


class ScoreTest(unittest.TestCase):
    def test_example_ad(self):
        result = score.score_ad(AD_ID, "XGBoost", DATE, fetch=fake_fetch)
        self.assertEqual(result, {"status": "ok", "verdict": "bargain", "gap_pct": -23,
                                  "predicted": 2873245, "price": 2200000})

    def test_example_detail(self):
        result = score.detail(AD_ID, "XGBoost", DATE, fetch=fake_fetch, search=lambda ad: [])
        self.assertEqual(result["shares"], {"bargain": 24, "fair": 39, "over": 37})
        self.assertEqual((result["count"], result["days"]), (445, 88))
        self.assertEqual((result["low"], result["high"]), (2298596, 3160570))
        self.assertEqual(result["similar"], [])

    def test_failing_search_keeps_the_verdict(self):
        def broken(ad):
            raise OSError("slow")
        result = score.detail(AD_ID, "XGBoost", DATE, fetch=fake_fetch, search=broken)
        self.assertEqual((result["status"], result["similar"]), ("ok", []))

    def assert_nodata(self, data):
        for call in (score.score_ad, score.detail):
            result = call(AD_ID, "XGBoost", DATE, fetch=lambda _: data)
            self.assertEqual(result, {"status": "nodata"})

    def test_nodata_model_name(self):
        for value in (None, "", "Dòng khác", "Dòng Khác", "dòng khác"):
            with self.subTest(value=value):
                self.assert_nodata(set_param(fixture(), "mobile_model", value))

    def test_nodata_price(self):
        for value in (None, 0, "abc"):
            data = fixture()
            data["ad"]["price"] = value
            with self.subTest(value=value):
                self.assert_nodata(data)
        data = fixture()
        del data["ad"]["price"]
        self.assert_nodata(data)

    def test_nodata_fetch(self):
        self.assertEqual(score.score_ad("1234567", "XGBoost", DATE, fetch=fake_fetch),
                         {"status": "nodata"})
        self.assert_nodata({"message": "entity not found"})

    def test_missing_storage_and_new_condition(self):
        no_storage = set_param(fixture(), "mobile_capacity", None)
        new = set_param(fixture(), "elt_condition", "Mới")
        odd = set_param(fixture(), "mobile_model", "Máy lạ 3000")
        for data in (no_storage, new, odd):
            for model in score.MODELS:
                result = score.detail(AD_ID, model, DATE, fetch=lambda _: data,
                                      search=lambda ad: [])
                self.assertEqual(result["status"], "ok")
                self.assertEqual(set(result["shares"]), {"bargain", "fair", "over"})

    def test_cutoff_boundaries(self):
        predicted = 1_000_000
        for price, expected in [(800_000, "bargain"), (800_001, "fair"), (1_099_999, "fair"),
                                (1_100_000, "over"), (500_000, "bargain"), (2_000_000, "over")]:
            with self.subTest(price=price):
                self.assertEqual(score.verdict(price, predicted)[0], expected)

    def test_share_boundaries(self):
        self.assertEqual(score.shares([80, 90, 110, 120], 80, 110),
                         {"bargain": 25, "fair": 25, "over": 50})
        self.assertEqual(score.shares([], 80, 110), {"bargain": 0, "fair": 0, "over": 0})

    def test_flags_come_from_features_file(self):
        self.assertEqual(len(score.FLAG_PATTERNS), 10)
        self.assertIn("thay pin", score.FLAG_PATTERNS["co_thay_pin"])
        phone = score.phone_from_ad(fixture())
        self.assertEqual(phone["co_thay_pin"], 0)  # the ad says "pin thay"
        self.assertEqual(phone["co_zin"], 1)

    def test_same_prediction_as_the_teams_predict(self):
        from src.end2end.predict import predict
        phone = score.phone_from_ad(fixture())
        for model in score.MODELS:
            self.assertAlmostEqual(score.predict_price(phone, DATE, model),
                                   predict(phone, date=DATE, model_name=model), places=2)


class SimilarTest(unittest.TestCase):
    def test_filters_live_results(self):
        ad = fixture()["ad"]

        def other(list_id, **changes):
            item = dict(ad, list_id=list_id, region_name="Hà Nội", price=1_000_000)
            item.update(changes)
            return item

        found = [dict(ad), other(1, price=0), other(2, price=None), other(3, elt_condition=3),
                 other(4, mobile_capacity=6), other(5, mobile_model=1)]
        found += [other(n) for n in range(10, 17)]
        found.append(other(20, region_name=ad["region_name"]))
        with mock.patch.object(chotot, "get_json", return_value={"ads": found}) as get:
            similar = chotot.search_similar(ad)
        url = get.call_args.args[0]
        for part in ("mobile_model=593", "mobile_capacity=5", "elt_condition=2"):
            self.assertIn(part, url)
        self.assertEqual([s["id"] for s in similar], [20, 10, 11, 12, 13])
        self.assertEqual(similar[0]["region"], "TP.HCM")
        self.assertEqual(similar[0]["url"], "https://www.chotot.com/20.htm")
        self.assertEqual(set(similar[0]), {"id", "price", "region", "image", "url"})


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patches = [mock.patch.object(chotot, "fetch_ad", fake_fetch),
                       mock.patch.object(chotot, "search_similar", lambda ad: [])]
        for patch in cls.patches:
            patch.start()
        cls.httpd = server.make_server(port=0)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for patch in cls.patches:
            patch.stop()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=30) as response:
                return response.status, json.load(response), response.headers
        except urllib.error.HTTPError as error:
            return error.code, json.load(error), error.headers

    def test_binds_loopback_only(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        self.assertEqual(server.PORT, 8600)

    def test_health_without_cors(self):
        status, body, headers = self.get("/health")
        self.assertEqual((status, body), (200, {"ok": True}))
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_one_bad_ad_does_not_fail_the_others(self):
        status, body, _ = self.get(f"/score?ids={AD_ID},999999&model=XGBoost&date={DATE}")
        self.assertEqual(status, 200)
        self.assertEqual(body[AD_ID]["verdict"], "bargain")
        self.assertEqual(body["999999"], {"status": "nodata"})

    def test_defaults_and_random_forest(self):
        _, body, _ = self.get(f"/score?ids={AD_ID}")
        self.assertEqual(body[AD_ID]["status"], "ok")
        _, forest, _ = self.get(f"/score?ids={AD_ID}&model=Random+Forest&date={DATE}")
        self.assertNotEqual(forest[AD_ID]["predicted"], 2873245)

    def test_ad_route(self):
        status, body, _ = self.get(f"/ad/{AD_ID}?model=XGBoost&date={DATE}")
        self.assertEqual((status, body["count"], body["gap_pct"]), (200, 445, -23))
        self.assertEqual(self.get("/ad/999999")[1], {"status": "nodata"})

    def test_bad_requests(self):
        too_many = ",".join(str(n) for n in range(100000, 100031))
        for path in ("/score", "/score?ids=", "/score?ids=1,a", "/score?ids=1,,2",
                     "/score?ids=../etc", "/score?ids=%C2%B2", f"/score?ids={too_many}",
                     f"/score?ids={AD_ID}&model=Nope", f"/score?ids={AD_ID}&date=29-12-2026",
                     f"/ad/{AD_ID}?date=2026-13-01", "/ad/abc", "/ad/1/2", "/ad/"):
            with self.subTest(path=path):
                self.assertIn(self.get(path)[0], (400, 404))
        self.assertEqual(self.get("/nothing")[0], 404)


if __name__ == "__main__":
    unittest.main()
