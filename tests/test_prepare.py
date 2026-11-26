import tempfile
import unittest
from datetime import date
from pathlib import Path

from tempest_forecast.prepare import prepare_daily


class PrepareTests(unittest.TestCase):
    def test_resolves_each_state_and_metric_on_a_complete_calendar(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "configs").mkdir()
            config = root / "configs" / "karnataka.toml"
            config.write_text(
                '[data]\nraw_dir = "."\nstates = ["Karnataka", "Kerala"]\n'
                'energy_file = "energy.csv"\npeak_file = "peak.csv"\n'
                'shortfall_file = "shortfall.csv"\n',
                encoding="utf-8",
            )
            header = "Date,Karnataka,Kerala\n"
            files = {
                "energy": "2024-01-01,10,20\n2024-01-01,10.0,21\n2024-01-03,,22\n",
                "peak": "2024-01-01,100,200\n2024-01-01,101,\n2024-01-03,102,202\n",
                "shortfall": "2024-01-01,0,0\n2024-01-03,3,\n",
            }
            for name, rows in files.items():
                (root / f"{name}.csv").write_text(header + rows, encoding="utf-8")
            records = {(row["state"], row["date"]): row for row in prepare_daily(config)}

        self.assertEqual(len(records), 6)
        first = records["Karnataka", date(2024, 1, 1)]
        self.assertEqual(first["energy_met_mu"], 10.0)
        self.assertEqual(first["energy_met_mu_status"], "duplicate_resolved")
        self.assertIsNone(first["peak_met_mw"])
        self.assertEqual(first["peak_met_mw_status"], "conflict")
        self.assertEqual(first["peak_unmet_mw"], 0.0)
        self.assertEqual(first["peak_unmet_mw_status"], "observed")
        other_state = records["Kerala", date(2024, 1, 1)]
        self.assertEqual(other_state["energy_met_mu_status"], "conflict")
        self.assertEqual(other_state["peak_met_mw"], 200.0)
        gap = records["Karnataka", date(2024, 1, 2)]
        self.assertEqual(gap["energy_met_mu_status"], "missing_date")
        blank = records["Karnataka", date(2024, 1, 3)]
        self.assertEqual(blank["energy_met_mu_status"], "missing_value")
