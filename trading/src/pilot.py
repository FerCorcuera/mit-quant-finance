"""Bounded read-only experiment: record frames and sample the prevailing quotes."""

import gzip
import json
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

if __package__:
    from .market_collector import DATA, capture
else:
    from market_collector import capture, DATA

import requests

ROOT = DATA.parent / "pilot"


def save(rows, path, schema=None):
    table = pa.Table.from_pylist(rows, schema=schema)
    tmp = path.with_suffix(".tmp")
    pq.write_table(
        table, tmp, compression="zstd", compression_level=6, use_dictionary=False
    )
    assert pq.read_table(tmp).equals(table)
    tmp.replace(path)


def signal(sample, threshold=0.9):
    bids = {side: sample[side + "_bid"] for side in ("Up", "Down")}
    if None in bids.values():
        return "Abstain"
    leaders = [side for side, bid in bids.items() if bid >= threshold]
    return leaders[0] if len(leaders) == 1 else "Abstain"


class Pilot:
    def __init__(self, start, on_sample=None):
        self.on_sample = on_sample
        self.start = start
        self.path = ROOT / f"{start}-{time.time_ns()}"
        self.path.mkdir(parents=True)
        self.frames = []
        self.samples = []
        self.quotes = {}
        self.seq = {}
        self.batch = 0
        self.last = None
        self.calls = set()
        if not on_sample:
            print(self.path, flush=True)

    def flush(self):
        pass

    def write(self, line):
        row = json.loads(line)
        ns = row["received_ns"]
        self.frames.append(
            dict(received_ns=ns, kind=row["kind"], payload=row.get("raw", line))
        )
        if len(self.frames) >= 20000:
            self.dump()
        if row["kind"] == "market":
            self.names = {v: k for k, v in row["tokens"].items()}
        if row["kind"] != "frame":
            return
        raw = json.loads(row["raw"])
        for event in raw if isinstance(raw, list) else [raw]:
            book = event["event_type"] == "book"
            for x in [event] if book else event.get("price_changes", []):
                side = self.names[x["asset_id"]]
                epoch, n = x.get("epoch"), x.get("seq")
                prev = self.seq.get(side)
                if (
                    prev
                    and prev[0] == epoch
                    and n is not None
                    and prev[1] is not None
                    and n <= prev[1]
                ):
                    continue
                self.seq[side] = (epoch, n)
                if book:
                    bid = max((float(o["price"]) for o in x["bids"]), default=0)
                    ask = min((float(o["price"]) for o in x["asks"]), default=1)
                else:
                    bid = float(x.get("best_bid") or 0)
                    ask = float(x.get("best_ask") or 1)
                self.quotes[side] = (bid, ask, ns)
        if self.last == ns // 10**9 or len(self.quotes) < 2:
            return
        self.last = ns // 10**9
        left = self.start + 300 - ns / 1e9
        if left <= 0:
            return
        sample = dict(received_ns=ns, seconds_left=left)
        for side in ("Up", "Down"):
            b, a, t = self.quotes[side]
            valid = 0 < b < a < 1 and ns - t <= 2e9
            for name, v in dict(bid=b, ask=a, mid=(a + b) / 2, spread=a - b).items():
                key = side + "_" + name
                sample[key] = round(v, 6) if valid else None
                old = self.samples[-1] if self.samples else None
                dt = (ns - old["received_ns"]) / 1e9 if old else 0
                sample[key + "_pp_s"] = (
                    round(100 * (v - old[key]) / dt, 5)
                    if valid and old and old[key] is not None and 0 < dt <= 2
                    else None
                )
        self.samples.append(sample)
        for k in (60, 30, 10):
            if k - 1.5 < left <= k and k not in self.calls:
                self.calls.add(k)
                leader = signal(sample)
                if not self.on_sample:
                    print("Checkpoint", k, leader, sample, flush=True)
                (self.path / f"call-{k}.txt").write_text(leader)
        if self.on_sample:
            self.on_sample(self, sample)
        elif len(self.samples) % 15 == 0:
            print(
                round(left, 2),
                "seconds left | Up",
                sample["Up_mid"],
                "Down",
                sample["Down_mid"],
                flush=True,
            )

    def dump(self):
        if self.frames:
            save(self.frames, self.path / f"frames-{self.batch}.parquet")
            self.batch += 1
            self.frames = []

    def close(self):
        self.dump()
        if self.samples:
            schema = pa.schema(
                [
                    (k, pa.int64() if k == "received_ns" else pa.float64())
                    for k in self.samples[0]
                ]
            )
            save(self.samples, self.path / "quotes.parquet", schema)
        print(len(self.samples), "samples", flush=True)


def resolve(path, quiet=False):
    start = int(path.name.split("-")[0])
    r = requests.get(
        f"https://gamma-api.polymarket.com/markets/slug/btc-updown-5m-{start}",
        timeout=8,
    )
    r.raise_for_status()
    m = r.json()
    prices = list(map(float, json.loads(m["outcomePrices"])))
    if m["closed"] and sorted(prices) == [0, 1]:
        winner = json.loads(m["outcomes"])[prices.index(1)]
    else:
        # Gamma can lag the matching engine after the round ends.
        response = requests.get(
            "https://clob.polymarket.com/markets/" + m["conditionId"], timeout=8
        )
        response.raise_for_status()
        book = response.json()
        winners = [
            t["outcome"] for t in book.get("tokens", []) if t.get("winner") is True
        ]
        if (
            not book.get("closed")
            or len(winners) != 1
            or winners[0] not in ("Up", "Down")
        ):
            if not quiet:
                print("Pending", start, flush=True)
            return False
        winner = winners[0]
    (path / "winner.txt").write_text(winner)
    if quiet:
        return True
    print("Official winner", winner, flush=True)
    for f in sorted(path.glob("call-*.txt")):
        side = f.read_text()
        print(f.stem, side, "skip" if side == "Abstain" else side == winner)
    return True


if __name__ == "__main__":
    if len(sys.argv) == 1:
        p = Pilot(int(time.time()) // 300 * 300)
        try:
            capture(p.start, time.monotonic() + 301, p)
        finally:
            p.close()
        for i in range(8):
            if resolve(p.path):
                break
            time.sleep(12)
    elif sys.argv[1] == "--resolve":
        resolve(Path(sys.argv[2]))
    elif sys.argv[1] == "--replay":
        f = Path(sys.argv[2])
        p = Pilot(int(f.name.split("-")[3]))
        with gzip.open(f, "rt") as stream:
            for line in stream:
                p.write(line)
        p.close()
