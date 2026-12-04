"""Reference implementation of the LATEST BY rectangle query.

Replays a stream row by row (file order) and, at every boundary row, reports
which current vehicles are inside each rectangle and which of them are late.

Semantics (from dataset_description.txt):
  * Per id keep the row with the greatest version (update_ts, batch).
    Equal or older versions are ignored, so the first one seen wins.
  * At the boundary row (id = 0) of batch b, the current vehicles are the ids
    whose kept row has batch == b and state == 1.
  * Inside: west <= lon <= east and south <= lat <= north.
  * Late: delay_s is known and > 180.

The Replayer owns these semantics. The spatial index (see spatial_index.py)
only stores positions and answers rectangle queries.

Input assumptions:
  * Late and re-sent rows: a row of an older batch may arrive late or be sent
    again after its batch has closed (as in S_disordered). It is ignored unless
    its version is strictly greater than the kept one. Query results follow the
    reference semantics for such streams because the snapshot filters on
    batch == b. The extra property "index.size() equals the number of current
    vehicles after a boundary" holds only if no row of a LATER batch arrives
    before an earlier boundary. If one does, results stay correct, but the index
    keeps that vehicle until a later boundary evicts it.
  * Boundaries must be non-decreasing in batch. A lower batch than the previous
    boundary raises ValueError; a repeated boundary of the same batch is allowed.
  * Vehicle ids are non-zero (id 0 is the boundary), coordinates are finite and
    timestamps are epoch seconds.
  * Memory: the index evicts vehicles whose kept row is from an older batch, but
    Replayer.kept keeps the newest row of every id ever seen. Neither is a fixed
    memory cap.

Usage:
  python latest_by.py data/S/vbb_updates.jsonl data/rectangles.csv --out out/S \\
      [--index scan|grid] [--cell-size 0.01]
writes out/S/matches.csv and out/S/counts.csv in the same format as
reference_matches.csv and reference_counts.csv.
"""

import argparse
import math
from pathlib import Path

import vbb_io
from spatial_index import INDEXES, ScanIndex, create_index, point_in_box

ACTIVE_STATE = 1
LATE_THRESHOLD_S = 180


def version(row):
    return (row["update_ts"], row["batch"])


def is_inside(row, rect):
    return point_in_box(row["lon"], row["lat"],
                        rect["west"], rect["east"], rect["south"], rect["north"])


def is_late(row):
    return row["delay_s"] is not None and row["delay_s"] > LATE_THRESHOLD_S


def is_boundary(row):
    return row["id"] == 0


class Replayer:
    """Applies LATEST BY to a stream and queries the index at each boundary.

    The index holds exactly the ids whose kept row is active (state 1) and
    whose kept batch is not older than the last boundary. It is used only
    through upsert/remove/query.

    Assumptions (see the module docstring for details):
      * Rows of older batches may arrive late or be re-sent; they are ignored
        unless their version is strictly greater. Results stay correct because
        snapshot() keeps only ids whose kept row has batch == b.
      * A row of a LATER batch that arrives before an earlier boundary is kept
        in the index (not reported) until a later boundary evicts it, so then
        index.size() can exceed the number of current vehicles. Results are
        still correct.
      * Boundaries are non-decreasing in batch: a lower batch raises
        ValueError; a repeated boundary is allowed.
      * Ids are non-zero, coordinates finite, timestamps epoch seconds.
      * Memory: the index evicts vehicles of older batches, but self.kept keeps
        the newest row of every id ever seen. Neither is a fixed memory cap.
    """

    def __init__(self, rectangles, index):
        self.rectangles = rectangles
        self.index = index
        self.kept = {}            # id -> row with the greatest version seen so far
        self.indexed_by_batch = {}  # batch -> ids in the index whose kept row has that batch
        self.last_boundary = None

    def update(self, row):
        """Keep row if it is strictly newer than the kept row for its id."""
        id = row["id"]
        old = self.kept.get(id)
        if old is not None and version(row) <= version(old):
            return
        self.kept[id] = row
        if old is not None:
            self.indexed_by_batch.get(old["batch"], set()).discard(id)
        if row["state"] == ACTIVE_STATE:
            self.index.upsert(id, row["lon"], row["lat"])
            self.indexed_by_batch.setdefault(row["batch"], set()).add(id)
        else:
            self.index.remove(id)

    def evict_before(self, batch):
        """Remove ids whose kept row is older than batch: they can never be current again."""
        for old_batch in [b for b in self.indexed_by_batch if b < batch]:
            for id in self.indexed_by_batch.pop(old_batch):
                self.index.remove(id)

    def snapshot(self, boundary):
        """Return (matches, counts) for the snapshot closed by this boundary row.

        matches: [batch, ts, rect, id, late] in rectangle order, then by id
        counts:  [batch, ts, rect, vehicles, late] one row per rectangle
        """
        batch, ts = boundary["batch"], boundary["ts"]
        if self.last_boundary is not None and batch < self.last_boundary:
            raise ValueError(f"boundary of batch {batch} arrived after batch {self.last_boundary}")
        self.last_boundary = batch
        self.evict_before(batch)

        matches, counts = [], []
        for rect in self.rectangles:
            found = self.index.query(rect["west"], rect["east"], rect["south"], rect["north"])
            inside = sorted(id for id in found if self.kept[id]["batch"] == batch)
            late = [is_late(self.kept[id]) for id in inside]
            counts.append([batch, ts, rect["rect"], len(inside), sum(late)])
            matches.extend([batch, ts, rect["rect"], id, l] for id, l in zip(inside, late))
        return matches, counts

    def process(self, row):
        """Feed one row. Returns (matches, counts) at a boundary, else None."""
        if is_boundary(row):
            return self.snapshot(row)
        self.update(row)
        return None


def evaluate(rows, rectangles, index=None):
    """Replay rows in order. Return (matches, counts) over all snapshots."""
    replayer = Replayer(rectangles, index if index is not None else ScanIndex())
    all_matches, all_counts = [], []
    for row in rows:
        result = replayer.process(row)
        if result is not None:
            all_matches.extend(result[0])
            all_counts.extend(result[1])
    return all_matches, all_counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("stream", help="vbb_updates.csv or vbb_updates.jsonl")
    parser.add_argument("rectangles", help="rectangles.csv")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--index", choices=sorted(INDEXES), default="scan",
                        help="spatial index to use (default: scan)")
    parser.add_argument("--cell-size", type=float, default=None,
                        help="grid cell size in degrees (grid only, default 0.01; ignored by scan)")
    args = parser.parse_args(argv)
    if args.cell_size is not None and not math.isfinite(args.cell_size):
        parser.error("--cell-size must be finite")
    if args.cell_size is not None and not args.cell_size > 0:
        parser.error("--cell-size must be > 0")

    rectangles = vbb_io.read_rectangles(args.rectangles)
    index = create_index(args.index, args.cell_size)
    matches, counts = evaluate(vbb_io.read_stream(args.stream), rectangles, index)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    vbb_io.write_typed_csv(out / "matches.csv", vbb_io.MATCHES_HEADER, matches)
    vbb_io.write_typed_csv(out / "counts.csv", vbb_io.COUNTS_HEADER, counts)
    print(f"{len(counts) // max(len(rectangles), 1)} snapshots, "
          f"{len(matches)} matches, index={args.index} -> {out}")


if __name__ == "__main__":
    main()
