import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow.parquet as pq
from src import pilot


class PilotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(pilot, "ROOT", Path(tmp.name)):
            self.p = pilot.Pilot(0)
        self.p.write(
            json.dumps(
                dict(received_ns=0, kind="market", tokens={"Up": "u", "Down": "d"})
            )
        )

    def quotes(self, second, seq, bid):
        events = []
        for asset, b in [("u", bid), ("d", round(0.99 - bid, 3))]:
            events.append(
                dict(
                    asset_id=asset,
                    event_type="book",
                    epoch="test",
                    seq=seq,
                    bids=[dict(price=b)],
                    asks=[dict(price=b + 0.01)],
                )
            )
        self.p.write(
            json.dumps(
                dict(
                    received_ns=int(second * 1e9), kind="frame", raw=json.dumps(events)
                )
            )
        )

    def test_velocity_and_checkpoint(self):
        self.quotes(239, 1, 0.88)
        self.quotes(240, 2, 0.90)
        self.quotes(240.2, 3, 0.75)
        self.p.close()
        rows = pq.read_table(self.p.path / "quotes.parquet").to_pylist()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["Up_mid_pp_s"], 2)
        self.assertEqual((self.p.path / "call-60.txt").read_text(), "Up")

    def test_stale_duplicate(self):
        self.quotes(237, 2, 0.91)
        self.quotes(240, 1, 0.97)
        self.assertIsNone(self.p.samples[-1]["Up_bid"])
        self.assertEqual((self.p.path / "call-60.txt").read_text(), "Abstain")

    def test_below_threshold(self):
        self.quotes(270, 1, 0.89)
        self.assertEqual((self.p.path / "call-30.txt").read_text(), "Abstain")
