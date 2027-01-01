import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import monitor
from src.pilot import save, signal


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def session(self, name):
        p = self.root / name
        p.mkdir()
        return p

    def test_duplicate_and_missing(self):
        a = self.session("300-1")
        b = self.session("300-2")
        (a / "call-60.txt").write_text("Down")
        (b / "call-60.txt").write_text("Up")
        (b / "call-30.txt").write_text("Abstain")
        (b / "winner.txt").write_text("Down")
        rows = monitor.merge([b, a])
        self.assertEqual(
            rows, [dict(start=300, winner="Down") | {60: "Down", 30: "Abstain"}]
        )
        self.assertNotIn(10, rows[0])

    def test_pending_excluded(self):
        rows = [
            {"winner": "Down", 60: "Up"},
            {"winner": "Pending", 60: "Up"},
            {"winner": "Up", 60: "Up"},
            {"winner": "Down", 60: "Abstain"},
        ]
        line = monitor.summary(rows).splitlines()[2].split()
        self.assertEqual(line, ["60s", "1/2", "50.0%", "66.7%", "1", "0"])

    def test_no_future_quote(self):
        a = self.session("300-1")
        save(
            [
                dict(seconds_left=t, Up_bid=b, Down_bid=round(0.99 - b, 2))
                for t, b in [(60.5, 0.99), (59.9, 0.85), (59.2, 0.95), (28, 0.95)]
            ],
            a / "quotes.parquet",
        )
        self.assertEqual(monitor.merge([a], 0.90)[0][60], "Abstain")
        row = monitor.merge([a], 0.80)[0]
        self.assertEqual(row[60], "Up")
        self.assertNotIn(30, row)
        self.assertFalse((a / "call-60.txt").exists())

    def test_resolution_once_per_closed_round(self):
        paths = [self.session(n) for n in ("300-1", "300-2", "600-1")]
        with patch.object(monitor, "sessions", return_value=paths), patch.object(
            monitor.time, "time", return_value=610
        ), patch.object(monitor, "resolve") as resolve:
            monitor.refresh()
            resolve.assert_called_once_with(paths[0], quiet=True)

    def test_invalid_books(self):
        self.assertEqual(signal({"Up_bid": None, "Down_bid": 0.99}), "Abstain")
        self.assertEqual(signal({"Up_bid": 0.91, "Down_bid": 0.93}), "Abstain")
