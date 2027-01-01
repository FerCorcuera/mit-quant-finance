# BTC Up or Down · Market observation

Start with [01 · Where does the probability come from?](notebooks/01_market_observation.ipynb). Open the notebook in VS Code and select the repository's Python environment. The saved outputs also work as a read-only walkthrough. No API key or live connection is required.

## Live monitor and multi-round evaluation

Open **Monitor.command** on macOS for the current and next five-minute windows. The monitor uses public market data only. It never trades. Keep the terminal open and the machine awake. Use Ctrl+C to stop. From the trading folder:

```sh
../.venv/bin/python -B -m src.monitor --rounds 12
../.venv/bin/python -B -m src.monitor --report
../.venv/bin/python -B -m src.monitor --refresh
../.venv/bin/python -B -m src.monitor --replay 0.85
```

The first command includes the current partial window. Add `--seconds 120` to cap capture time. Resolution checks run in a separate thread every 20 seconds. After a normal end at a round boundary the monitor retries the last pending result six times at 15-second intervals. Use `--refresh` later to check outstanding results. The report and replay commands work offline.

The reference rule predicts the winning outcome at 60, 30 and 10 seconds remaining. It requires valid quotes on both sides and exactly one best bid of at least 90¢. The midpoint and its velocity are displayed for context. See the pilot section for sampling details. Reconnects create new segments. Observations may be missing during a disconnect. Run one monitor per dataset.

**Read the scorecard.** Each row uses a different horizon. Accuracy is hits divided by directional calls. Coverage is directional calls divided by all settled rounds in the dataset, including partial rounds. An abstention means the rule saw a sample and declined to predict. Missing means no checkpoint was recorded. Pending rounds do not affect either percentage. Earlier pilot sessions are included. The earliest recorded call per round and horizon wins, even if it was an abstention.

**Replay.** The recorded report writes `data/pilot/results.csv`. Replay applies a new bid threshold to the first eligible saved sample at each checkpoint, writing a separate CSV. It cannot change live calls. Recheck 0.90 before experimenting. Compare rules on the same rounds, set aside newer rounds for validation and avoid selecting a rule by accuracy alone. No returns are simulated.

**Data scope.** The raw Parquet batches retain public trade events, including price, size and transaction hash when provided. These messages alone cannot reliably identify a trader. No wallet tracking is enabled.

## 1.2 · Record public market data

From the trading directory, use Python 3.11+ with the dependencies in `requirements-observer.txt`. The repository virtual environment already has them.

```sh
../.venv/bin/python src/market_collector.py --seconds 60
../.venv/bin/python src/audit.py data/raw/*.jsonl.gz
```

The first command records the current BTC five-minute market for a bounded period. It uses public GET requests and a read-only [market WebSocket](https://docs.polymarket.com/market-data/realtime-data). No wallet, credentials, or simulated orders are involved. Stop early with Ctrl+C. Use `--inspect FILE` for an offline count of messages by type.

Each connection creates a separate gzip JSON Lines file under `data/raw/`, excluded from Git. File names contain the round start (Unix seconds) and connection attempt time (Unix nanoseconds). The market header maps Up and Down to asset IDs. Each frame stores the original text in `raw` and the local receipt time in `received_ns`. Decode the text as a single event or a list. Keep exchange timestamps separate from receipt times.

The recorder reconnects on errors and switches markets at five-minute boundaries. Expect gaps during reconnects and rollover. First and last rounds can be partial. A disconnect or missing end marker warrants inspection. The recorder stops after five consecutive failures or if less than 2 GB is available before a connection. No automatic deletion or background service is configured.

Run the audit on completed files. It compares sequence numbers per asset within each publisher epoch. Older or equal updates can overlap the initial snapshot. Never apply them twice. Forward jumps are warnings to investigate before replay. An absence of warnings does not prove complete coverage. The audit does not rebuild the book or determine the winning outcome.

## Five-minute paper trading simulator

The simulator starts with $100 in paper funds. It reads public Polymarket data and never sends orders.

### Run on macOS

Open `Start.command` with Python 3 installed. Keep Terminal open and the Mac awake. Press Control+C to stop. Open `Summary.command` to check the balance and reversal counts. The simulator resumes from `state.json` and checks pending outcomes during subsequent rounds.

From the trading directory, run `python3 bot.py` to start, `python3 bot.py --summary` for a local report, or `python3 bot.py --once` for one live snapshot. Run `python3 -m unittest` for offline tests.

### Experiment

- From 70 to 22 seconds before close, each side shows the best bid, lowest ask and size available at that ask. A missing ask appears as `None`.
- At 60 and 30 seconds before close, the simulator allows up to four seconds of delay to record the side with the highest bid above $0.50. Reversal counts exclude observations without a favorite.
- Only the 60-second signal can trigger a simulated purchase. The next reading must confirm the same favorite with at least 52 seconds left. The ask must be unchanged or lower, at most $0.95, with at least five contracts available.
- The simulator buys five contracts and deducts the estimated fee and purchase cost. It credits $5 for a win once the market closes with outcome prices of 1 and 0. Available cash excludes open positions. Realized profit and loss covers settled trades only.

These experimental rules cannot capture cancellations between snapshots or measure Chainlink latency. The observations do not identify traders or establish a trading advantage.

[Example market rules](https://polymarket.com/event/btc-updown-5m-1798757100) · [Fees](https://docs.polymarket.com/trading/fees)

## Parquet pilot · One live round

From this directory, with the observer dependencies installed:

```sh
../.venv/bin/python -B src/pilot.py
# Convert an earlier recorder file offline, or recheck a pending result:
../.venv/bin/python -B src/pilot.py --replay data/raw/RECORDING.jsonl.gz
../.venv/bin/python -B src/pilot.py --resolve data/pilot/RUN_DIRECTORY
../.venv/bin/python -B -m unittest
```

Replace the uppercase placeholders with actual names. The pilot monitors the rest of the current round, then polls Gamma for up to eight checks. Scoring requires a closed Gamma market with final 0/1 prices or a closed CLOB market with a single explicit winner. No wallet, orders or simulated positions are involved. This is a bounded experiment. A connection failure ends the run.

Each run has a unique directory under data/pilot. The frame files use Parquet with Zstandard compression and retain original WebSocket text for replay. Sort batches by numeric suffix. The separate quotes.parquet table contains numeric bid, ask, midpoint and spread in dollars, with finite differences in percentage points per second. Each sample uses the first received frame in a UTC second after both sides have appeared. Empty seconds stay missing. Differences use actual receipt intervals up to two seconds. Missing, crossed or stale quotes (over two seconds old) produce nulls. Older or equal sequence values in a publisher epoch are skipped. This pilot does not certify uninterrupted book coverage.

At 60, 30 and 10 seconds remaining, use the first sample up to 1.5 seconds late. Require two valid books and a best bid of at least $0.90 to call a favorite. Otherwise abstain. A missing call file means the checkpoint was missed. Each call is saved before resolution. Only the bid threshold determines the call. The velocities are recorded for later comparison. The three checkpoints share one outcome and must be evaluated separately across rounds.
