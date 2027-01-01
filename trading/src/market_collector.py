"""Read-only BTC five-minute market recorder. All timestamps are UTC epoch times."""

import argparse
import gzip
import json
import shutil
import time
from collections import Counter
from pathlib import Path

import requests
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

DATA = Path(__file__).resolve().parent.parent / "data" / "raw"
WS = "wss://ws-subscriptions-clob.polymarket.com/ws/market"


def discover(start):
    slug = f"btc-updown-5m-{start}"
    response = requests.get(
        f"https://gamma-api.polymarket.com/markets/slug/{slug}", timeout=8
    )
    response.raise_for_status()
    market = response.json()
    ids = json.loads(market["clobTokenIds"])
    tokens = dict(zip(json.loads(market["outcomes"]), ids, strict=True))
    if market["closed"] or market["slug"] != slug or set(tokens) != {"Up", "Down"}:
        raise ValueError("Unexpected or closed market")
    return market, tokens


def record(out, kind, **fields):
    row = dict(received_ns=time.time_ns(), kind=kind, **fields)
    out.write(json.dumps(row, separators=(",", ":")) + "\n")


def capture(start, deadline, out):
    market, tokens = discover(start)
    record(out, "market", tokens=tokens, market=market)
    with connect(WS, open_timeout=8, close_timeout=2, ping_interval=None) as ws:
        ws.send(
            json.dumps(
                dict(
                    type="market",
                    assets_ids=list(tokens.values()),
                    custom_feature_enabled=True,
                )
            )
        )
        record(out, "subscribed")
        last_ping = last_message = last_flush = time.monotonic()
        while time.time() < start + 300 and time.monotonic() < deadline:
            now = time.monotonic()
            if now - last_message > 25:
                raise TimeoutError("No frames in 25 seconds")
            if now - last_ping >= 10:
                ws.send("PING")
                last_ping = now
            if now - last_flush >= 5:
                out.flush()
                last_flush = now
            try:
                frame = ws.recv(timeout=1)
            except TimeoutError:
                continue
            last_message = time.monotonic()
            if frame != "PONG":
                record(out, "frame", raw=frame)
        record(out, "end")


def inspect(path):
    counts = Counter()
    snapshots = set()
    times = []
    with gzip.open(path, "rt") as stream:
        for line in stream:
            row = json.loads(line)
            if row["kind"] == "market":
                tokens = row["tokens"]
            if row["kind"] != "frame":
                continue
            times.append(row["received_ns"])
            raw = json.loads(row["raw"])
            for event in raw if isinstance(raw, list) else [raw]:
                kind = event["event_type"]
                counts[kind] += 1
                if kind == "book":
                    snapshots.add(event["asset_id"])
    if not times or not set(tokens.values()) <= snapshots:
        raise ValueError("Missing initial order books")
    print(
        path.name,
        len(times),
        "frames",
        dict(counts),
        round((times[-1] - times[0]) / 1e9, 2),
        "seconds",
        path.stat().st_size,
        "bytes",
    )


def run(seconds):
    DATA.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + seconds
    failures = 0
    while time.monotonic() < deadline:
        if shutil.disk_usage(DATA).free < 2_000_000_000:
            raise SystemExit("Stopped: less than 2 GB free")
        start = int(time.time()) // 300 * 300
        path = DATA / f"btc-updown-5m-{start}-{time.time_ns()}.jsonl.gz"
        print("Recording", path, flush=True)
        with gzip.open(path, "xt", compresslevel=3) as out:
            try:
                capture(start, deadline, out)
            except (
                OSError,
                WebSocketException,
                requests.RequestException,
                ValueError,
                KeyError,
            ) as exc:
                record(out, "disconnect", error=str(exc))
                print("Disconnected:", repr(exc), flush=True)
                failures += 1
            else:
                failures = 0
        if failures:
            if failures >= 5:
                raise SystemExit("Stopped after five connection failures")
            time.sleep(max(0, min(2**failures, deadline - time.monotonic())))
        else:
            inspect(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--inspect", type=Path, help="Read one local recording offline")
    args = parser.parse_args()
    if args.inspect:
        inspect(args.inspect)
    elif args.seconds < 1:
        parser.error("Specify a positive duration")
    else:
        try:
            run(args.seconds)
        except KeyboardInterrupt:
            print("Stopped by user")
