import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tempest_forecast.server import REPORTS_DIR, create_server


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get_json(self, path: str) -> dict:
        with urlopen(f"{self.base}{path}") as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_static_pages_and_assets_serve_cleanly(self):
        for path in (
            "/index.html",
            "/overview.html",
            "/models.html",
            "/forecast.html",
            "/rolling.html",
            "/data.html",
            "/protocol.html",
            "/export.html",
            "/static/css/site.css",
            "/static/css/tokens.css",
            "/static/js/core.js",
            "/static/js/charts.js",
            "/static/js/pages-explore.js",
            "/static/js/pages-diagnostics.js",
            "/static/js/app.js",
            "/static/fonts/DMSans.ttf",
        ):
            with urlopen(f"{self.base}{path}") as resp:
                self.assertEqual(resp.status, 200, path)

    def test_catalog_and_api_endpoints_when_reports_exist(self):
        catalog = self.get_json("/api/catalog")
        self.assertEqual(len(catalog["states"]), 7)
        self.assertIn("ridge_hist_gb", catalog["models"])

        if not (REPORTS_DIR / "experiments" / "karnataka_energy_met_mu_extended_weather").exists():
            self.skipTest("Real experiment outputs not present in reports/")

        ov = self.get_json("/api/overview?target=energy_met_mu&horizon=1&weather_set=extended&metric=mae")
        self.assertEqual(len(ov["states_table"]), 7)
        self.assertIn("Karnataka", ov["horizon_series_by_state"])

        mod = self.get_json("/api/models?state=Karnataka&target=energy_met_mu&horizon=1&weather_set=extended&split=benchmark")
        self.assertTrue(mod["available"])
        self.assertGreater(len(mod["uncertainty"]), 0)
        self.assertIsNotNone(mod["high_load_threshold"])

        mod_all = self.get_json("/api/models?state=All%20states&target=energy_met_mu&horizon=1&weather_set=extended")
        self.assertTrue(mod_all["available"])
        self.assertEqual(len(mod_all["states_included"]), 7)

        fc = self.get_json("/api/forecast?state=Karnataka&target=energy_met_mu&horizon=1&weather_set=extended&split=benchmark")
        self.assertTrue(fc["available"])
        self.assertGreater(len(fc["series"]), 500)
        self.assertIn("load_cutoff_date", fc["series"][0])

        rl = self.get_json("/api/rolling?state=Karnataka&target=energy_met_mu&weather_set=core")
        self.assertTrue(rl["available"])
        self.assertEqual(len(rl["metrics"]["weather_delay_0"]["rolling_folds"]), 8)

        dq = self.get_json("/api/data-quality?state=Karnataka&target=energy_met_mu")
        self.assertIn("observed", dq["status_counts"])
        self.assertGreater(len(dq["calendar"]), 3000)

        pr = self.get_json("/api/protocol?state=Karnataka&target=energy_met_mu&horizon=1&weather_set=extended")
        self.assertTrue(pr["available"])
        self.assertIn("input_sha256", pr["protocol"])

        with urlopen(f"{self.base}/api/export?kind=comparison&format=csv&state=Karnataka&target=energy_met_mu&horizon=1&weather_set=extended") as resp:
            self.assertEqual(resp.status, 200)
            csv_text = resp.read().decode("utf-8")
            self.assertIn("ridge_hist_gb", csv_text)

    def test_invalid_run_request_returns_400(self):
        req = Request(
            f"{self.base}/api/run",
            data=json.dumps({"state": "InvalidState"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 400)

