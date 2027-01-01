"""Read-only multi-round monitor and checkpoint evaluation."""

import argparse
import csv
import shutil
import sys
import time
from datetime import datetime, timezone
from threading import Event, Thread

import pyarrow.parquet as pq
import requests
from websockets.exceptions import WebSocketException

from .pilot import ROOT, Pilot, capture, resolve, signal

HORIZONS = (60, 30, 10)


def sessions():
    return sorted(
        p for p in ROOT.glob("*-*") if p.is_dir() and p.name.split("-")[0].isdigit()
    )


def merge(paths, threshold=None):
    rounds = {}
    for p in sorted(paths):
        start = int(p.name.split("-")[0])
        row = rounds.setdefault(start, dict(start=start, winner="Pending"))
        file = p / "winner.txt"
        if file.exists() and (winner := file.read_text().strip()) in ("Up", "Down"):
            row["winner"] = winner
        if threshold is not None:
            if not (p / "quotes.parquet").exists():
                continue
            quotes = pq.read_table(p / "quotes.parquet").to_pylist()
        for k in HORIZONS:
            if k in row:
                continue
            if threshold is None:
                call = p / f"call-{k}.txt"
                if call.exists():
                    row[k] = call.read_text().strip()
            else:
                sample = next(
                    (q for q in quotes if k - 1.5 < q["seconds_left"] <= k), None
                )
                if sample:
                    row[k] = signal(sample, threshold)
    return list(rounds.values())


def ratio(num, den):
    return f"{num/den:.1%}" if den else "—"


def summary(rows):
    settled = [r for r in rows if r["winner"] != "Pending"]
    lines = [
        f"Rounds {len(rows)}    Settled {len(settled)}    Pending {len(rows)-len(settled)}",
        " Left    Hits/Calls   Accuracy   Coverage   Abstain   Missing",
    ]
    for k in HORIZONS:
        calls = [r for r in settled if r.get(k) in ("Up", "Down")]
        hits = sum(r[k] == r["winner"] for r in calls)
        abstain = sum(r.get(k) == "Abstain" for r in settled)
        missing = sum(k not in r for r in settled)
        lines.append(
            f"{k:4}s    {hits:4}/{len(calls):<5}   {ratio(hits,len(calls)):>7}   {ratio(len(calls),len(settled)):>8}   {abstain:7}   {missing:7}"
        )
    return "\n".join(lines)


def report(threshold=None):
    rows = merge(sessions(), threshold)
    print(
        "Recorded calls"
        if threshold is None
        else f"Offline replay | bid >= {threshold:.1%}"
    )
    print(summary(rows))
    if rows:
        target = ROOT / (
            "results.csv" if threshold is None else f"replay-{threshold}.csv"
        )
        with target.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["start_utc", "winner", "60s", "30s", "10s"])
            for r in rows:
                w.writerow(
                    [
                        datetime.fromtimestamp(r["start"], timezone.utc).isoformat(),
                        r["winner"],
                        *[r.get(k, "Missing") for k in HORIZONS],
                    ]
                )
        print(target)


def render(start, s, calls, stats):
    left = int(s["seconds_left"] + 0.999)
    stamp = datetime.fromtimestamp(start, timezone.utc).strftime("%H:%M UTC")
    lines = [
        f"BTC / 5 MIN    {stamp}    {left//60}:{left%60:02d} left    READ ONLY",
        "─" * 62,
        "Side    Bid     Ask     Mid    Spread    ΔMid/s    Midpoint",
    ]
    for side in ("Up", "Down"):
        b, a, m, d, v = [
            s[side + "_" + k] for k in ("bid", "ask", "mid", "spread", "mid_pp_s")
        ]
        if m is None:
            lines.append(f"{side:<6}  Quote unavailable")
            continue
        vel = f"{v:+6.2f}" if v is not None else "     —"
        n = round(m * 12)
        lines.append(
            f"{side:<5} {100*b:5.1f}¢  {100*a:5.1f}¢  {m:6.1%}  {100*d:5.1f}¢  {vel} pp  "
            + "█" * n
            + "·" * (12 - n)
        )
    lines += [
        "─" * 62,
        "Bid ≥ 90¢    "
        + "    ".join(
            f"{k}s {calls.get(k,'—' if left>k else 'Missed')}" for k in HORIZONS
        ),
        "",
        stats,
    ]
    return "\n".join(lines)


def refresh():
    done = set()
    paths = sessions()
    for p in paths:
        if (p / "winner.txt").exists():
            done.add(p.name.split("-")[0])
    for p in paths:
        key = p.name.split("-")[0]
        if int(key) + 300 > time.time() or key in done:
            continue
        done.add(key)
        try:
            resolve(p, quiet=True)
        except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
            print("Settlement deferred:", exc, file=sys.stderr)


def live(rounds, seconds):
    ROOT.mkdir(parents=True, exist_ok=True)
    stop = Event()
    interrupted = False
    stats = ["Checking official outcomes…"]

    def worker():
        while not stop.is_set():
            refresh()
            stats[0] = summary(merge(sessions()))
            stop.wait(20)

    thread = Thread(target=worker, daemon=True)
    thread.start()
    end = min(
        time.time() + seconds if seconds else float("inf"),
        (int(time.time()) // 300 + rounds) * 300,
    )

    def update(p, s):
        calls = {k: (p.path / f"call-{k}.txt").read_text() for k in p.calls}
        if (
            sys.stdout.isatty()
            or len(p.samples) % 15 == 1
            or any(k - 1 < s["seconds_left"] <= k for k in HORIZONS)
        ):
            print(
                ("\033[2J\033[H" if sys.stdout.isatty() else "")
                + render(p.start, s, calls, stats[0]),
                flush=True,
            )

    try:
        while time.time() < end:
            if shutil.disk_usage(ROOT.parent).free < 2_000_000_000:
                raise SystemExit("Low disk space")
            p = Pilot(int(time.time()) // 300 * 300, update)
            try:
                capture(p.start, time.monotonic() + end - time.time(), p)
            except (
                OSError,
                WebSocketException,
                requests.RequestException,
                ValueError,
                KeyError,
            ) as exc:
                print("Reconnecting:", exc, file=sys.stderr)
                time.sleep(3)
            finally:
                p.close()
    except KeyboardInterrupt:
        interrupted = True
    finally:
        stop.set()
        thread.join()
        try:
            if not interrupted:
                refresh()
                if end % 300 == 0:
                    for _ in range(6):
                        if not any(
                            r["start"] == end - 300 and r["winner"] == "Pending"
                            for r in merge(sessions())
                        ):
                            break
                        print("Waiting for the final official outcome…", flush=True)
                        time.sleep(15)
                        refresh()
        except KeyboardInterrupt:
            pass
        finally:
            report()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--report", action="store_true")
    group.add_argument("--refresh", action="store_true")
    group.add_argument("--replay", type=float, metavar="BID")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seconds", type=int)
    a = parser.parse_args()
    if a.rounds < 1 or (a.seconds is not None and a.seconds < 1):
        parser.error("Use positive limits")
    if a.replay is not None and not 0.5 < a.replay < 1:
        parser.error("Bid must be between 0.5 and 1")
    if a.refresh:
        refresh()
    if a.report or a.refresh or a.replay is not None:
        report(a.replay)
    else:
        live(a.rounds, a.seconds)
