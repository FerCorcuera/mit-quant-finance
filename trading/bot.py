"""Local paper trading simulator. Uses public GET requests only."""

import argparse
import fcntl
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

root = Path(__file__).resolve().parent
file = root / "state.json"


def get(url):
    return json.loads(subprocess.check_output(["curl", "-fsS", "--max-time", "5", url]))


def market(t):
    return get("https://gamma-api.polymarket.com/markets/slug/btc-updown-5m-" + str(t))


def book(token):
    b = get("https://clob.polymarket.com/book?token_id=" + token)
    age = time.time() - float(b["timestamp"]) / 1000
    if not -2 <= age <= 5:
        raise ValueError(f"Stale order book, age {age:.1f}s")
    bid = max([float(x["price"]) for x in b["bids"]], default=0)
    a = min(b["asks"], key=lambda x: float(x["price"]), default=None)
    return [bid, float(a["price"]) if a else None, float(a["size"]) if a else 0]


def save(s):
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2))
    tmp.replace(file)


def favorite(q):
    side = max(q, key=lambda k: q[k][0])
    return side if q[side][0] > 0.5 else None


def trade(s, r, q, rate):
    side = r["60"]["favorite"]
    if not side or favorite(q) != side:
        return
    limit = r["60"]["books"][side][1]
    bid, p, size = q[side]
    if not limit or not p or p > limit or size < 5 or not bid < p <= 0.95:
        return
    fee = round(5 * rate * p * (1 - p), 5)
    cost = round(5 * p + fee, 5)
    if cost > s["balance"]:
        return
    r["purchase"] = dict(side=side, price=p, fee=fee, cost=cost)
    s["balance"] = round(s["balance"] - cost, 5)


def settle(s, r, m):
    if "winner" in r or not m["closed"]:
        return
    prices = list(map(float, json.loads(m["outcomePrices"])))
    if sorted(prices) != [0, 1]:
        return
    winner = json.loads(m["outcomes"])[prices.index(1)]
    r["winner"] = winner
    if "purchase" in r:
        c = r["purchase"]
        payout = 5 if winner == c["side"] else 0
        r["net_pnl"] = round(payout - c["cost"], 5)
        s["balance"] = round(s["balance"] + payout, 5)
    print("Outcome", winner, "Net P&L", r.get("net_pnl", 0), "balance", s["balance"])


def report(s):
    rows = list(s["rounds"].values())
    print(
        "Available paper balance (USD)",
        s["balance"],
        "| Open positions",
        sum("purchase" in r and "winner" not in r for r in rows),
    )
    for k in ["60", "30"]:
        results = [
            r[k]["favorite"] == r["winner"]
            for r in rows
            if "winner" in r and r.get(k, {}).get("favorite")
        ]
        print(k, "s | losing favorites", results.count(False), "out of", len(results))
    print("Realized P&L", round(sum(r.get("net_pnl", 0) for r in rows), 5))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--summary", action="store_true", help="Show saved results and exit"
    )
    mode.add_argument(
        "--once", action="store_true", help="Fetch one live snapshot and exit"
    )
    args = parser.parse_args()
    lock = open(root / ".lock", "a")
    if not args.summary:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(
                "Ya hay una sesión activa. Usa Summary.command para consultar el balance."
            )
            return
    s = json.loads(file.read_text()) if file.exists() else dict(balance=100, rounds={})
    report(s)
    if args.summary:
        return
    last = 0
    check = 0
    while True:
        try:
            t = int(time.time()) // 300 * 300
            if t != last:
                m = market(t)
                tokens = dict(
                    zip(json.loads(m["outcomes"]), json.loads(m["clobTokenIds"]))
                )
                if (
                    set(tokens) != {"Up", "Down"}
                    or "twap-60s" not in m["resolutionSource"]
                ):
                    raise ValueError("Contract changed. Check the market rules.")
                if (m.get("feeSchedule") or {}).get("exponent") != 1:
                    raise ValueError("Check the market fee schedule.")
                print(m["question"], m.get("feeSchedule"), m.get("acceptingOrders"))
                last = t
            left = t + 300 - time.time()
            if not args.once and left > 70 and time.time() > check:
                check = time.time() + 20
                for key, r in list(s["rounds"].items())[::-1]:
                    if int(key) < t and "winner" not in r and time.time() < t + 228:
                        settle(s, r, market(key))
                        save(s)
            elif left > 70 and not args.once:
                time.sleep(2)
                continue
            if not args.once and not 22 <= left <= 70:
                time.sleep(2)
                continue
            with ThreadPoolExecutor(2) as pool:
                q = dict(zip(tokens, pool.map(book, tokens.values())))
            left = round(t + 300 - time.time(), 2)
            print(left, "s", q, flush=True)
            if args.once:
                break
            r = s["rounds"].setdefault(str(t), {})
            for k in (60, 30):
                if k - 4 <= left <= k and str(k) not in r:
                    r[str(k)] = dict(seconds_left=left, books=q, favorite=favorite(q))
                    save(s)
                elif (
                    k == 60
                    and "60" in r
                    and "attempt" not in r
                    and 52 <= left < r["60"]["seconds_left"]
                ):
                    r["attempt"] = dict(seconds_left=left, books=q)
                    if m.get("acceptingOrders") and float(m["orderMinSize"]) <= 5:
                        trade(s, r, q, float(m["feeSchedule"]["rate"]))
                    save(s)
                    print("Simulated purchase", r.get("purchase", "skipped"))
            time.sleep(1)
        except Exception as e:
            print("Error", repr(e), flush=True)
            if args.once:
                raise
            time.sleep(4)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
