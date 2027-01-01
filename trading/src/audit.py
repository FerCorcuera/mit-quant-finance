"""Audit order book sequence numbers without modifying recorded events."""

import gzip
import json
import sys
from collections import Counter


def audit(path):
    latest = {}
    stats = Counter()
    with gzip.open(path, "rt") as stream:
        for line in stream:
            row = json.loads(line)
            if row["kind"] != "frame":
                stats[row["kind"]] += 1
                continue
            batch = json.loads(row["raw"])
            for event in batch if isinstance(batch, list) else [batch]:
                snapshot = event.get("event_type") == "book"
                for item in [event] if snapshot else event.get("price_changes", []):
                    asset = item["asset_id"]
                    seq = item.get("seq")
                    epoch = item.get("epoch")
                    if seq is None or epoch is None:
                        stats["unsequenced"] += 1
                        continue
                    previous = latest.get(asset)
                    if not previous or previous[0] != epoch:
                        if previous:
                            stats["epoch_changes"] += 1
                        if not snapshot:
                            stats["missing_baseline"] += 1
                    elif seq <= previous[1]:
                        stats["older_or_equal"] += 1
                        continue
                    elif seq > previous[1] + 1:
                        stats["forward_jumps"] += 1
                    latest[asset] = (epoch, seq)
                    stats["snapshots" if snapshot else "changes"] += 1
    return dict(stats)


if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(path, audit(path))
