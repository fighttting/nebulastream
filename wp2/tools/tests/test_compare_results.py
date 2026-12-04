import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare_results  # noqa: E402
import vbb_io  # noqa: E402


def match(batch, rect, id, late=False, ts=100):
    return {"batch": batch, "ts": ts, "rect": rect, "id": id, "late": late}


def count(batch, rect, vehicles, late=0, ts=100):
    return {"batch": batch, "ts": ts, "rect": rect, "vehicles": vehicles, "late": late}


class DetectKindTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(compare_results.detect_kind([match(1, "R", 1)]), "matches")
        self.assertEqual(compare_results.detect_kind([count(1, "R", 1)]), "counts")
        self.assertIsNone(compare_results.detect_kind([]))

    def test_unknown_columns(self):
        with self.assertRaises(ValueError):
            compare_results.detect_kind([{"foo": 1}])


class CompareMatchesTest(unittest.TestCase):
    def test_equal_in_any_order(self):
        a = [match(1, "R", 1), match(1, "R", 2), match(2, "R", 1)]
        self.assertEqual(compare_results.compare(list(reversed(a)), a), [])

    def test_extra_column_is_ignored(self):
        actual = [dict(match(1, "R", 1), extra=5)]
        self.assertEqual(compare_results.compare(actual, [match(1, "R", 1)]), [])

    def test_missing_vehicle(self):
        problems = compare_results.compare([match(1, "R", 1)], [match(1, "R", 1), match(1, "R", 2)])
        self.assertEqual(len(problems), 1)
        self.assertIn("batch 1 R", problems[0])
        self.assertIn("missing", problems[0])

    def test_wrong_late_flag(self):
        problems = compare_results.compare([match(1, "R", 1, late=True)], [match(1, "R", 1)])
        self.assertIn("unexpected", problems[0])

    def test_duplicate_row_is_a_difference(self):
        problems = compare_results.compare([match(1, "R", 1)] * 2, [match(1, "R", 1)])
        self.assertIn("duplicate", problems[0])

    def test_wrong_timestamp(self):
        self.assertEqual(len(compare_results.compare([match(1, "R", 1, ts=5)], [match(1, "R", 1)])), 1)

    def test_whole_snapshot_missing(self):
        problems = compare_results.compare([], [match(3, "R", 1)])
        self.assertIn("batch 3 R: 0 rows, expected 1", problems[0])


class CompareCountsTest(unittest.TestCase):
    def test_equal(self):
        a = [count(1, "R", 2, 1), count(1, "Q", 0)]
        self.assertEqual(compare_results.compare(a[::-1], a), [])

    def test_wrong_count(self):
        problems = compare_results.compare([count(1, "R", 2)], [count(1, "R", 3)])
        self.assertEqual(len(problems), 1)
        self.assertIn("batch 1 R", problems[0])

    def test_mixed_kinds(self):
        problems = compare_results.compare([count(1, "R", 1)], [match(1, "R", 1)])
        self.assertIn("different result kinds", problems[0])


class MainTest(unittest.TestCase):
    def run_main(self, actual_rows, expected_rows):
        with tempfile.TemporaryDirectory() as tmp:
            a, e = Path(tmp) / "a.csv", Path(tmp) / "e.csv"
            vbb_io.write_typed_csv(a, vbb_io.MATCHES_HEADER, actual_rows)
            vbb_io.write_typed_csv(e, vbb_io.MATCHES_HEADER, expected_rows)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = compare_results.main([str(a), str(e)])
            return code, out.getvalue()

    def test_exit_code_zero_when_equal(self):
        code, out = self.run_main([[1, 100, "R", 1, True]], [[1, 100, "R", 1, True]])
        self.assertEqual(code, 0)
        self.assertIn("OK", out)

    def test_exit_code_one_when_different(self):
        code, out = self.run_main([[1, 100, "R", 1, True]], [[1, 100, "R", 2, True]])
        self.assertEqual(code, 1)
        self.assertIn("FAIL: 1 differences", out)


class KindFromColumnsTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(compare_results.kind_from_columns(["batch", "ts", "rect", "id", "late"]),
                         "matches")
        self.assertEqual(compare_results.kind_from_columns(["batch", "ts", "rect", "vehicles", "late"]),
                         "counts")

    def test_extra_columns_allowed(self):
        self.assertEqual(compare_results.kind_from_columns(
            ["extra", "late", "id", "rect", "ts", "batch"]), "matches")

    def test_no_header(self):
        self.assertIsNone(compare_results.kind_from_columns([]))

    def test_unknown_or_ambiguous_columns(self):
        for columns in [["foo"], ["batch", "ts", "rect", "id"],
                        ["batch", "ts", "rect", "id", "vehicles", "late"]]:
            with self.subTest(columns=columns), self.assertRaises(ValueError):
                compare_results.kind_from_columns(columns)


class HeaderKindMainTest(unittest.TestCase):
    """Kinds come from the typed header, so header-only files are compared correctly."""

    HEADERS = {"matches": vbb_io.MATCHES_HEADER, "counts": vbb_io.COUNTS_HEADER}
    ROWS = {"matches": [[1, 100, "R", 7, True]], "counts": [[1, 100, "R", 1, 1]]}

    def run_main(self, actual, expected):
        """actual/expected: (kind, rows) or (header list, rows)."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, (header, rows) in [("a.csv", actual), ("e.csv", expected)]:
                path = Path(tmp) / name
                if isinstance(header, str):
                    header = self.HEADERS[header]
                vbb_io.write_typed_csv(path, header, rows)
                paths.append(str(path))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = compare_results.main(paths)
            return code, out.getvalue()

    def test_empty_files_of_different_kinds_fail_both_directions(self):
        for actual, expected in [("counts", "matches"), ("matches", "counts")]:
            with self.subTest(actual=actual, expected=expected):
                code, out = self.run_main((actual, []), (expected, []))
                self.assertEqual(code, 1)
                self.assertIn("different result kinds: ['counts', 'matches']", out)
                self.assertNotIn("OK", out)

    def test_non_empty_files_of_different_kinds_fail_both_directions(self):
        for actual, expected in [("counts", "matches"), ("matches", "counts")]:
            with self.subTest(actual=actual, expected=expected):
                code, out = self.run_main((actual, self.ROWS[actual]), (expected, self.ROWS[expected]))
                self.assertEqual(code, 1)
                self.assertIn("different result kinds: ['counts', 'matches']", out)

    def test_one_empty_one_not_of_different_kinds_fail_both_directions(self):
        for actual, expected in [("counts", "matches"), ("matches", "counts")]:
            for empty_side in ["actual", "expected"]:
                with self.subTest(actual=actual, expected=expected, empty=empty_side):
                    a_rows = [] if empty_side == "actual" else self.ROWS[actual]
                    e_rows = [] if empty_side == "expected" else self.ROWS[expected]
                    code, out = self.run_main((actual, a_rows), (expected, e_rows))
                    self.assertEqual(code, 1)
                    self.assertIn("different result kinds", out)

    def test_same_kind_both_empty_is_ok(self):
        for kind in ["matches", "counts"]:
            with self.subTest(kind=kind):
                code, out = self.run_main((kind, []), (kind, []))
                self.assertEqual(code, 0)
                self.assertIn("OK: results match", out)

    def test_same_kind_one_empty_reports_per_batch_and_rect_both_directions(self):
        for kind in ["matches", "counts"]:
            for empty_side in ["actual", "expected"]:
                with self.subTest(kind=kind, empty=empty_side):
                    a_rows = [] if empty_side == "actual" else self.ROWS[kind]
                    e_rows = [] if empty_side == "expected" else self.ROWS[kind]
                    code, out = self.run_main((kind, a_rows), (kind, e_rows))
                    self.assertEqual(code, 1)
                    self.assertIn("batch 1 R:", out)
                    self.assertIn("FAIL: 1 differences", out)

    def test_extra_columns_and_row_order_still_ignored(self):
        header = vbb_io.MATCHES_HEADER + ["extra:UINT64:NOT_NULLABLE"]
        actual = [[2, 100, "R", 9, False, 5], [1, 100, "R", 7, True, 6]]
        expected = [[1, 100, "R", 7, True], [2, 100, "R", 9, False]]
        code, out = self.run_main((header, actual), ("matches", expected))
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
