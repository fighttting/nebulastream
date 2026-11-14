"""Make a larger synthetic stream by copying the vehicles of a real one.

Each copy of the input gets new ids and one fixed position offset
(dlon, dlat) for all of its rows, so trajectories stay consistent.
ts, update_ts, batch, state and delay_s are unchanged.

  * Copies: ceil(N / vehicles_in_input). The last copy keeps a seeded random
    sample of vehicles so that exactly N distinct vehicles remain.
  * Ids: copy c of the vehicle with rank r (in sorted original ids) gets
    id c * vehicles_in_input + r + 1. Ids are unique, never 0 (the boundary
    id) and at most copies * vehicles_in_input; the truncated last copy
    leaves gaps.
  * Offsets: copy 0 gets (0, 0), i.e. it is the input itself.
      dense:  other copies get an offset in [-jitter, +jitter] degrees.
      spread: other copies get an offset of up to half the width/height of the
              active bounding box of the input, spreading them across the city.
    Offsets are applied only to active rows (state 1); other rows keep (0, 0).
  * Order: the input is cut at its boundary rows. Inside each piece every input
    row is written once per copy (copy 0 first), then the original boundary row.
    Each copy keeps the original row order and every batch stays contiguous.

NES LatestByKey supports at most 100,000 distinct keys, hence the limit.

Usage:
  python scale_data.py --input data/L/vbb_updates.jsonl --output out/L10k.jsonl \\
      --target-vehicles 10000 --mode spread --seed 42
"""

import argparse
import json
import math
import random
import sys
from pathlib import Path

import latest_by
import vbb_io
from spatial_index import ScanIndex

MAX_VEHICLES = 100_000
DEFAULT_RECTANGLES = Path(__file__).resolve().parents[2] / "data" / "rectangles.csv"


def read_raw_jsonl(path):
    """Read JSON lines keeping the original key names (e.g. upper-case)."""
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def lower(raw):
    return {k.lower(): v for k, v in raw.items()}


def key_names(raw):
    """Map lower-case field name -> the key name used in the file."""
    return {k.lower(): k for k in raw}


def split_at_boundaries(raws):
    """Return [(rows, boundary_row)]. A trailing piece without boundary gets None."""
    pieces, current = [], []
    for raw in raws:
        if lower(raw)["id"] == 0:
            pieces.append((current, raw))
            current = []
        else:
            current.append(raw)
    if current:
        pieces.append((current, None))
    return pieces


def make_offsets(copies, mode, rng, jitter_deg, bbox):
    """Return one (dlon, dlat) per copy; copy 0 is not moved."""
    if mode == "dense":
        half_lon = half_lat = jitter_deg
    elif mode == "spread":
        west, east, south, north = bbox
        half_lon, half_lat = (east - west) / 2, (north - south) / 2
    else:
        raise ValueError(f"unknown mode {mode!r}")
    offsets = [(0.0, 0.0)]
    for _ in range(copies - 1):
        offsets.append((round(rng.uniform(-half_lon, half_lon), 6),
                        round(rng.uniform(-half_lat, half_lat), 6)))
    return offsets


class Plan:
    """Which copies exist, which vehicles they contain, their ids and offsets."""

    def __init__(self, raws, target, mode="dense", seed=42, jitter_deg=0.001):
        if not 1 <= target <= MAX_VEHICLES:
            raise ValueError(f"target must be between 1 and {MAX_VEHICLES}, got {target}")
        rows = [lower(r) for r in raws]
        ids = sorted({r["id"] for r in rows if r["id"] != 0})
        if not ids:
            raise ValueError("input has no vehicles")
        self.vehicles_in_input = len(ids)
        self.rank = {id: i for i, id in enumerate(ids)}
        self.copies = math.ceil(target / len(ids))

        rng = random.Random(seed)
        last_size = target - (self.copies - 1) * len(ids)
        self.last_copy_ids = set(rng.sample(ids, last_size))
        self.offsets = make_offsets(self.copies, mode, rng, jitter_deg,
                                    vbb_io.active_bounding_box(rows))

    def new_id(self, copy, original_id):
        return copy * self.vehicles_in_input + self.rank[original_id] + 1

    def includes(self, copy, original_id):
        return copy < self.copies - 1 or original_id in self.last_copy_ids


def copy_row(raw, names, copy, plan):
    """Return the row as it appears in the given copy (same key names)."""
    row = lower(raw)
    out = dict(raw)
    out[names["id"]] = plan.new_id(copy, row["id"])
    if row["state"] == 1:
        dlon, dlat = plan.offsets[copy]
        out[names["lon"]] = round(row["lon"] + dlon, 6)
        out[names["lat"]] = round(row["lat"] + dlat, 6)
    return out


def generate(raws, plan):
    """Yield the scaled stream as raw dicts, in output order."""
    if not raws:
        return
    names = key_names(raws[0])
    for rows, boundary in split_at_boundaries(raws):
        for raw in rows:
            original_id = lower(raw)["id"]
            for copy in range(plan.copies):
                if plan.includes(copy, original_id):
                    yield copy_row(raw, names, copy, plan)
        if boundary is not None:
            yield boundary


class Stats:
    """Collects what the scaled stream looks like while it is written."""

    def __init__(self, rectangles):
        self.rectangles = rectangles
        self.replayer = latest_by.Replayer(rectangles, ScanIndex())
        self.vehicles = set()
        self.rows = 0
        self.rows_in_batch = 0
        self.rows_per_batch = []
        self.inside = {r["rect"]: [] for r in rectangles}  # rect -> count per snapshot

    def add(self, raw):
        row = lower(raw)
        result = self.replayer.process(row)
        if result is None:
            self.rows += 1
            self.rows_in_batch += 1
            self.vehicles.add(row["id"])
            return
        self.rows_per_batch.append(self.rows_in_batch)
        self.rows_in_batch = 0
        for _, _, rect, vehicles, _ in result[1]:
            self.inside[rect].append(vehicles)

    def report(self):
        lines = [f"vehicles: {len(self.vehicles)}",
                 f"rows (without boundaries): {self.rows}",
                 f"batches: {len(self.rows_per_batch)}"]
        if self.rows_per_batch:
            lines.append("rows per batch: " + min_max_mean(self.rows_per_batch))
        lines.append("current vehicles inside each rectangle (per snapshot):")
        for rect in self.rectangles:
            counts = self.inside[rect["rect"]]
            lines.append(f"  {rect['rect']}: " + (min_max_mean(counts) if counts else "no snapshots"))
        return "\n".join(lines)


def min_max_mean(values):
    return f"min {min(values)}, max {max(values)}, mean {sum(values) / len(values):.1f}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--input", required=True, help="vbb_updates.jsonl")
    parser.add_argument("--output", required=True, help="output .jsonl")
    parser.add_argument("--target-vehicles", type=int, required=True,
                        help=f"distinct vehicles in the output, at most {MAX_VEHICLES}")
    parser.add_argument("--mode", choices=["dense", "spread"], default="dense")
    parser.add_argument("--jitter-deg", type=float, default=0.001,
                        help="maximum offset per axis in dense mode (degrees)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rectangles", default=str(DEFAULT_RECTANGLES),
                        help="rectangles for the statistics (default: data/rectangles.csv)")
    args = parser.parse_args(argv)

    if not 1 <= args.target_vehicles <= MAX_VEHICLES:
        parser.error(f"--target-vehicles must be between 1 and {MAX_VEHICLES} "
                     "(NES LatestByKey limit)")

    raws = read_raw_jsonl(args.input)
    plan = Plan(raws, args.target_vehicles, args.mode, args.seed, args.jitter_deg)
    stats = Stats(vbb_io.read_rectangles(args.rectangles))

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for raw in generate(raws, plan):
            f.write(json.dumps(raw) + "\n")
            stats.add(raw)

    print(f"input vehicles: {plan.vehicles_in_input}, copies: {plan.copies}, "
          f"mode: {args.mode}, seed: {args.seed} -> {out}")
    print(stats.report())
    return 0


if __name__ == "__main__":
    sys.exit(main())
