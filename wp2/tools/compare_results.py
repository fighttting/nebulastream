"""Compare a query result with a reference answer.

Works for both result kinds, detected from the typed header (so files with
a header but no data rows still have a kind):
  * matches: batch, ts, rect, id, late       (one row per vehicle)
  * counts:  batch, ts, rect, vehicles, late (one row per rectangle)

Row order and extra columns are ignored. The comparison is done per
(batch, rect), so the report says which snapshot and rectangle are wrong.

Usage:
  python compare_results.py out/S/matches.csv data/S/reference_matches.csv
Exit code 0 if equal, 1 if not.
"""

import argparse
import csv
import sys
from collections import defaultdict

import vbb_io

MATCHES_COLUMNS = {"batch", "ts", "rect", "id", "late"}
COUNTS_COLUMNS = {"batch", "ts", "rect", "vehicles", "late"}


def kind_from_columns(columns):
    """Return 'matches' or 'counts' from header column names; None if there is no header.

    Extra columns are allowed. A header with neither (or both) column sets is an error.
    """
    columns = set(columns)
    if not columns:
        return None
    is_matches = MATCHES_COLUMNS <= columns
    is_counts = COUNTS_COLUMNS <= columns
    if is_matches != is_counts:
        return "matches" if is_matches else "counts"
    raise ValueError(f"cannot tell result kind from columns {sorted(columns)}")


def read_result(path):
    """Return (kind, rows) of a result CSV; the kind comes from the header."""
    with open(path, newline="", encoding="utf-8") as f:
        header = next(csv.reader(f), [])
    columns = [vbb_io.column_name(c) for c in header]
    rows = list(vbb_io.read_typed_csv(path)) if header else []
    return kind_from_columns(columns), rows


def detect_kind(rows):
    """Return 'matches' or 'counts' from the columns of the first row."""
    if not rows:
        return None
    if "id" in rows[0]:
        return "matches"
    if "vehicles" in rows[0]:
        return "counts"
    raise ValueError(f"cannot tell result kind from columns {sorted(rows[0])}")


def group(rows, kind):
    """Map (batch, rect) -> the answer for that snapshot and rectangle.

    matches: sorted list of (id, late, ts), duplicates kept so they show up
    counts:  list of (vehicles, late, ts)
    """
    groups = defaultdict(list)
    for r in rows:
        key = (r["batch"], r["rect"])
        if kind == "matches":
            groups[key].append((r["id"], bool(r["late"]), r["ts"]))
        else:
            groups[key].append((r["vehicles"], r["late"], r["ts"]))
    return {k: sorted(v) for k, v in groups.items()}


def compare(actual_rows, expected_rows, actual_kind=None, expected_kind=None):
    """Return a list of human-readable differences (empty when equal).

    A kind given explicitly (e.g. from the file header) is used as is; otherwise
    it is detected from the rows, which is impossible for an empty list.
    """
    kinds = {actual_kind or detect_kind(actual_rows),
             expected_kind or detect_kind(expected_rows)} - {None}
    if len(kinds) > 1:
        return [f"different result kinds: {sorted(kinds)}"]
    kind = kinds.pop() if kinds else "matches"

    actual, expected = group(actual_rows, kind), group(expected_rows, kind)
    problems = []
    for key in sorted(set(actual) | set(expected), key=lambda k: (k[0], str(k[1]))):
        got, want = actual.get(key, []), expected.get(key, [])
        if got == want:
            continue
        batch, rect = key
        if kind == "matches":
            missing = sorted(set(want) - set(got))
            extra = sorted(set(got) - set(want))
            line = f"batch {batch} {rect}: {len(got)} rows, expected {len(want)}"
            if missing:
                line += f"; missing (id, late, ts) {missing}"
            if extra:
                line += f"; unexpected {extra}"
            if not missing and not extra:
                line += "; duplicate rows"
        else:
            line = f"batch {batch} {rect}: got (vehicles, late, ts) {got}, expected {want}"
        problems.append(line)
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("actual", help="result CSV to check")
    parser.add_argument("expected", help="reference CSV")
    args = parser.parse_args(argv)

    actual_kind, actual_rows = read_result(args.actual)
    expected_kind, expected_rows = read_result(args.expected)
    problems = compare(actual_rows, expected_rows, actual_kind, expected_kind)
    for p in problems:
        print(p)
    print("OK: results match" if not problems else f"FAIL: {len(problems)} differences")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
