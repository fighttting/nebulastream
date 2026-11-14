"""Read and write the VBB test-dataset files.

CSV files have typed headers such as ``id:UINT64:NOT_NULLABLE``; only the
part before the first ``:`` is the column name. JSONL files use upper-case
keys (``ID``, ``TS``, ...). Both are returned as dicts with lower-case keys.
An empty CSV field or a JSON ``null`` in ``delay_s`` means "unknown" (None).

Rows are yielded in file order. Nothing is sorted or deduplicated.
"""

import csv
import json
from pathlib import Path

STREAM_FIELDS = ("id", "ts", "update_ts", "batch", "state", "lon", "lat", "delay_s")
INT_FIELDS = {"id", "ts", "update_ts", "batch", "state", "delay_s", "vehicles"}
FLOAT_FIELDS = {"lon", "lat", "west", "east", "south", "north"}

MATCHES_HEADER = ["batch:UINT64:NOT_NULLABLE", "ts:UINT64:NOT_NULLABLE",
                  "rect:VARSIZED:NOT_NULLABLE", "id:UINT64:NOT_NULLABLE",
                  "late:BOOLEAN:NOT_NULLABLE"]
COUNTS_HEADER = ["batch:UINT64:NOT_NULLABLE", "ts:UINT64:NOT_NULLABLE",
                 "rect:VARSIZED:NOT_NULLABLE", "vehicles:UINT64:NOT_NULLABLE",
                 "late:UINT64:NOT_NULLABLE"]


def column_name(header_cell):
    """'delay_s:INT64:IS_NULLABLE' -> 'delay_s'."""
    return header_cell.split(":", 1)[0].strip().lower()


def parse_value(name, text):
    """Convert one CSV cell. Empty text means None (unknown)."""
    text = text.strip()
    if text == "" or text.lower() == "null":
        return None
    if name in INT_FIELDS:
        return int(text)
    if name in FLOAT_FIELDS:
        return float(text)
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    if text.lstrip("-").isdigit():
        return int(text)
    return text


def read_typed_csv(path):
    """Yield each row of a typed-header CSV as a dict with converted values."""
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        names = [column_name(c) for c in next(reader)]
        for cells in reader:
            if not cells:
                continue
            yield {n: parse_value(n, c) for n, c in zip(names, cells)}


def read_jsonl(path):
    """Yield each JSON line as a dict with lower-case keys."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield {k.lower(): v for k, v in json.loads(line).items()}


def read_stream(path):
    """Yield stream rows from a .csv or .jsonl file, in file order."""
    path = Path(path)
    if path.suffix == ".jsonl":
        rows = read_jsonl(path)
    elif path.suffix == ".csv":
        rows = read_typed_csv(path)
    else:
        raise ValueError(f"unsupported stream file: {path}")
    for row in rows:
        missing = [f for f in STREAM_FIELDS if f not in row]
        if missing:
            raise ValueError(f"{path}: row is missing {missing}: {row}")
        yield row


def active_bounding_box(rows):
    """Return (west, east, south, north) over rows with state 1 (active).

    Other states carry the placeholder position (0, 0) and are skipped.
    """
    lons, lats = [], []
    for row in rows:
        if row["state"] == 1:
            lons.append(row["lon"])
            lats.append(row["lat"])
    if not lons:
        raise ValueError("no active rows, cannot compute a bounding box")
    return min(lons), max(lons), min(lats), max(lats)


def read_rectangles(path):
    """Return the rectangles as a list of dicts, in file order."""
    return list(read_typed_csv(path))


def write_typed_csv(path, header, rows):
    """Write rows (lists of values) under a typed header. Booleans become true/false.

    Lines end in CRLF, like the shipped reference files, so outputs can be
    compared byte for byte.
    """
    def cell(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        return "" if v is None else str(v)

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\r\n")
        writer.writerow(header)
        for row in rows:
            writer.writerow([cell(v) for v in row])
