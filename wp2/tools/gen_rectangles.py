"""Generate query rectangles of a given size relative to a bounding box.

Each fraction is an AREA fraction of the bounding box: a rectangle with
fraction f has the bounding box's aspect ratio and sides scaled by sqrt(f).
Rectangles are centered at the given positions and are not clipped, so a
rectangle centered near the edge may reach outside the bounding box.

The bounding box is either given with --bbox or computed from the active
rows (state 1) of a stream with --input.

Output has the same format as data/rectangles.csv. Names look like
"a0.1pct_c0": area 0.1 % of the box, centre number 0.

Usage:
  python gen_rectangles.py --input data/L/vbb_updates.jsonl --output out/rects.csv \\
      --fractions 0.1%,1%,10%,50% --center 13.4050,52.5200 --center 13.30,52.51
"""

import argparse
import math
import sys
from pathlib import Path

import vbb_io

RECTANGLES_HEADER = ["rect:VARSIZED:NOT_NULLABLE", "west:FLOAT64:NOT_NULLABLE",
                     "east:FLOAT64:NOT_NULLABLE", "south:FLOAT64:NOT_NULLABLE",
                     "north:FLOAT64:NOT_NULLABLE"]
DEFAULT_FRACTIONS = "0.1%,1%,10%,50%"


def parse_fraction(text):
    """'1%' -> 0.01, '0.01' -> 0.01. Must be in (0, 1]."""
    text = text.strip()
    value = float(text[:-1]) / 100 if text.endswith("%") else float(text)
    if not 0 < value <= 1:
        raise ValueError(f"fraction must be in (0, 1], got {text!r}")
    return value


def parse_numbers(text, count, what):
    parts = [float(p) for p in text.split(",")]
    if len(parts) != count:
        raise ValueError(f"{what} needs {count} comma-separated numbers, got {text!r}")
    return parts


def fraction_label(fraction):
    return f"a{fraction * 100:g}pct"


def make_rectangle(bbox, fraction, center):
    """Return (west, east, south, north) with area fraction * bbox area around center."""
    west, east, south, north = bbox
    scale = math.sqrt(fraction)
    half_w = (east - west) * scale / 2
    half_h = (north - south) * scale / 2
    lon, lat = center
    return (round(lon - half_w, 6), round(lon + half_w, 6),
            round(lat - half_h, 6), round(lat + half_h, 6))


def generate(bbox, fractions, centers):
    """Return rows [name, west, east, south, north] for every fraction and centre."""
    rows = []
    for fraction in fractions:
        for i, center in enumerate(centers):
            rows.append([f"{fraction_label(fraction)}_c{i}", *make_rectangle(bbox, fraction, center)])
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", help="stream (.jsonl or .csv) to take the bounding box from")
    source.add_argument("--bbox", help="west,east,south,north")
    parser.add_argument("--output", required=True, help="output CSV")
    parser.add_argument("--fractions", default=DEFAULT_FRACTIONS,
                        help=f"area fractions, e.g. 0.1%%,1%% or 0.001 (default {DEFAULT_FRACTIONS})")
    parser.add_argument("--center", action="append", default=[],
                        help="lon,lat of a rectangle centre; repeatable (default: bbox centre)")
    args = parser.parse_args(argv)

    try:
        if args.bbox:
            bbox = tuple(parse_numbers(args.bbox, 4, "--bbox"))
            if bbox[0] >= bbox[1] or bbox[2] >= bbox[3]:
                raise ValueError("--bbox needs west < east and south < north")
        else:
            bbox = vbb_io.active_bounding_box(vbb_io.read_stream(args.input))
        fractions = [parse_fraction(f) for f in args.fractions.split(",")]
        centers = [tuple(parse_numbers(c, 2, "--center")) for c in args.center]
    except ValueError as e:
        parser.error(str(e))
    if not centers:
        centers = [((bbox[0] + bbox[1]) / 2, (bbox[2] + bbox[3]) / 2)]

    rows = generate(bbox, fractions, centers)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    vbb_io.write_typed_csv(args.output, RECTANGLES_HEADER, rows)
    print(f"bbox west {bbox[0]}, east {bbox[1]}, south {bbox[2]}, north {bbox[3]}")
    print(f"{len(rows)} rectangles -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
