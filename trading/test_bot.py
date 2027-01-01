import unittest

from bot import favorite, settle, trade


class Test(unittest.TestCase):
    def setUp(self):
        self.s = {"balance": 100}
        self.q = {"Up": [0.79, 0.8, 10], "Down": [0.20, 0.21, 10]}
        self.r = {"60": dict(favorite=favorite(self.q), books=self.q)}

    def test_skip(self):
        for quote in (
            [0.8, 0.81, 10],
            [0.79, 0.80, 4],
            [0.79, None, 0],
            [0.49, 0.50, 10],
        ):
            trade(self.s, self.r, dict(self.q, Up=quote), 0.05)
            self.assertEqual(self.s["balance"], 100)

    def test_win(self):
        trade(self.s, self.r, self.q, 0.05)
        self.assertEqual(self.s["balance"], 95.96)
        for _ in range(2):
            settle(
                self.s,
                self.r,
                dict(closed=True, outcomes='["Down","Up"]', outcomePrices='["0","1"]'),
            )
        self.assertEqual(self.s["balance"], 100.96)

    def test_loss(self):
        trade(self.s, self.r, self.q, 0.05)
        settle(
            self.s,
            self.r,
            dict(closed=True, outcomes='["Up","Down"]', outcomePrices='["0","1"]'),
        )
        self.assertEqual(self.r["net_pnl"], -4.04)
