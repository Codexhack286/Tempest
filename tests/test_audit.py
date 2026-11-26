import tempfile
import unittest
from pathlib import Path

from tempest_forecast.audit import describe_csv


class AuditTests(unittest.TestCase):
    def run_audit(self, content: str) -> dict:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "electricity.csv"
            path.write_text(content, encoding="utf-8")
            return describe_csv(path, "Date", ["Karnataka"])

    def test_identifies_calendar_gaps_and_conflicts_separately(self):
        report = self.run_audit(
            "Date,Karnataka\n"
            "2024-01-01,1\n"
            "2024-01-01,1.0\n"
            "2024-01-01,\n"
            "2024-01-04,0\n"
            "2024-01-04,-5\n"
        )
        self.assertEqual(report["raw_rows"], 5)
        self.assertEqual(report["duplicate_dates"], 2)
        self.assertEqual(report["excess_duplicate_rows"], 3)
        self.assertEqual(report["missing_calendar_dates"], 2)
        self.assertEqual(
            report["calendar_gaps"],
            [{"start": "2024-01-02", "end": "2024-01-03", "days": 2}],
        )
        field = report["fields"]["Karnataka"]
        self.assertEqual(field["conflicting_dates"], ["2024-01-04"])
        self.assertEqual(field["missing_rows_by_year"], {2024: 1})
        self.assertEqual(field["zero_rows"], 1)
        self.assertEqual(field["negative_rows"], 1)

    def test_rejects_missing_required_column(self):
        with self.assertRaisesRegex(ValueError, "missing columns Karnataka"):
            self.run_audit("Date,Kerala\n2024-01-01,42\n")

    def test_rejects_nonfinite_input_with_row_number(self):
        with self.assertRaisesRegex(ValueError, "electricity.csv:2: non-finite"):
            self.run_audit("Date,Karnataka\n2024-01-01,inf\n")
