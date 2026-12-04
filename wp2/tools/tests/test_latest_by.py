import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import latest_by  # noqa: E402
import spatial_index  # noqa: E402
import vbb_io  # noqa: E402

RECT = {"rect": "R", "west": 10.0, "east": 20.0, "south": 50.0, "north": 60.0}
OTHER = {"rect": "Q", "west": 0.0, "east": 1.0, "south": 0.0, "north": 1.0}


def row(id, batch, update_ts, state=1, lon=15.0, lat=55.0, delay_s=0, ts=None):
    return {"id": id, "ts": ts if ts is not None else batch * 10, "update_ts": update_ts,
            "batch": batch, "state": state, "lon": lon, "lat": lat, "delay_s": delay_s}


def boundary(batch, ts=None):
    ts = ts if ts is not None else batch * 10
    return row(0, batch, ts, state=0, lon=0.0, lat=0.0, delay_s=None, ts=ts)


def ids(matches):
    return [m[3] for m in matches]


class PredicateTest(unittest.TestCase):
    def test_inside_is_closed_on_all_edges(self):
        for lon, lat in [(10.0, 55.0), (20.0, 55.0), (15.0, 50.0), (15.0, 60.0), (10.0, 50.0)]:
            self.assertTrue(latest_by.is_inside(row(1, 1, 1, lon=lon, lat=lat), RECT), (lon, lat))

    def test_outside(self):
        for lon, lat in [(9.999, 55.0), (20.001, 55.0), (15.0, 49.999), (15.0, 60.001)]:
            self.assertFalse(latest_by.is_inside(row(1, 1, 1, lon=lon, lat=lat), RECT), (lon, lat))

    def test_late_threshold_is_strict(self):
        self.assertFalse(latest_by.is_late(row(1, 1, 1, delay_s=180)))
        self.assertTrue(latest_by.is_late(row(1, 1, 1, delay_s=181)))

    def test_unknown_delay_is_not_late(self):
        self.assertFalse(latest_by.is_late(row(1, 1, 1, delay_s=None)))


class VersionTest(unittest.TestCase):
    def evaluate(self, rows, rects=(RECT,)):
        return latest_by.evaluate(rows, list(rects))

    def test_newer_update_ts_replaces(self):
        matches, _ = self.evaluate([row(1, 1, 100, lon=0.0), row(1, 1, 101), boundary(1)])
        self.assertEqual(ids(matches), [1])

    def test_older_version_arriving_late_is_ignored(self):
        rows = [row(1, 1, 100), boundary(1),
                row(1, 2, 200), row(1, 1, 100, lon=0.0),  # stale copy from batch 1
                boundary(2)]
        matches, _ = self.evaluate(rows)
        self.assertEqual([(m[0], m[3]) for m in matches], [(1, 1), (2, 1)])

    def test_equal_version_is_ignored_first_wins(self):
        rows = [row(1, 1, 100, delay_s=0), row(1, 1, 100, delay_s=999), boundary(1)]
        matches, _ = self.evaluate(rows)
        self.assertEqual(matches, [[1, 10, "R", 1, False]])

    def test_batch_breaks_update_ts_tie(self):
        # Same update_ts, higher batch -> newer, so the vehicle stays current.
        rows = [row(1, 1, 100), boundary(1), row(1, 2, 100), boundary(2)]
        matches, _ = self.evaluate(rows)
        self.assertEqual([m[0] for m in matches], [1, 2])

    def test_higher_update_ts_wins_over_higher_batch(self):
        # Batch-2 row has an older update_ts than the kept batch-1 row: ignored,
        # so the kept row's batch is 1 and the vehicle is not current in batch 2.
        rows = [row(1, 1, 500), boundary(1), row(1, 2, 400), boundary(2)]
        matches, _ = self.evaluate(rows)
        self.assertEqual([m[0] for m in matches], [1])

    def test_duplicates_counted_once(self):
        _, counts = self.evaluate([row(1, 1, 100), row(1, 1, 100), boundary(1)])
        self.assertEqual(counts, [[1, 10, "R", 1, 0]])


class CurrentVehicleTest(unittest.TestCase):
    def test_absent_vehicle_is_not_current(self):
        rows = [row(1, 1, 100), row(2, 1, 100), boundary(1), row(2, 2, 200), boundary(2)]
        matches, _ = latest_by.evaluate(rows, [RECT])
        self.assertEqual([(m[0], m[3]) for m in matches], [(1, 1), (1, 2), (2, 2)])

    def test_absent_vehicle_returns_when_seen_again(self):
        rows = [row(1, 1, 100), boundary(1), boundary(2), row(1, 3, 300), boundary(3)]
        matches, _ = latest_by.evaluate(rows, [RECT])
        self.assertEqual([m[0] for m in matches], [1, 3])

    def test_non_active_states_are_not_current(self):
        rows = [row(i, 1, 100, state=s) for i, s in [(2, 2), (3, 3), (4, 4), (5, 5)]]
        rows += [row(1, 1, 100, state=1), boundary(1)]
        matches, _ = latest_by.evaluate(rows, [RECT])
        self.assertEqual(ids(matches), [1])

    def test_cancellation_removes_vehicle(self):
        rows = [row(1, 1, 100), boundary(1), row(1, 2, 200, state=2), boundary(2)]
        _, counts = latest_by.evaluate(rows, [RECT])
        self.assertEqual([c[3] for c in counts], [1, 0])

    def test_late_row_for_closed_batch_does_not_change_that_batch(self):
        # A batch-1 row arriving after boundary 1 can only affect later snapshots,
        # and with batch 1 it is never current in batch 2.
        rows = [boundary(1), row(1, 1, 100), boundary(2)]
        _, counts = latest_by.evaluate(rows, [RECT])
        self.assertEqual([c[3] for c in counts], [0, 0])


class OutputTest(unittest.TestCase):
    def test_counts_per_rectangle_including_zero_and_matches_sorted(self):
        rows = [row(9, 1, 100, delay_s=300), row(3, 1, 100, delay_s=None),
                row(5, 1, 100, lon=0.5, lat=0.5), boundary(1, ts=1234)]
        matches, counts = latest_by.evaluate(rows, [RECT, OTHER])
        self.assertEqual(counts, [[1, 1234, "R", 2, 1], [1, 1234, "Q", 1, 0]])
        self.assertEqual(matches, [[1, 1234, "R", 3, False], [1, 1234, "R", 9, True],
                                   [1, 1234, "Q", 5, False]])

    def test_vehicle_in_overlapping_rectangles_matches_both(self):
        big = dict(RECT, rect="BIG", west=0.0, east=100.0)
        matches, _ = latest_by.evaluate([row(1, 1, 100), boundary(1)], [RECT, big])
        self.assertEqual([m[2] for m in matches], ["R", "BIG"])

    def test_cli_writes_reference_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stream = tmp / "s.jsonl"
            stream.write_text(
                '{"ID": 1, "TS": 10, "UPDATE_TS": 5, "BATCH": 1, "STATE": 1, '
                '"LON": 15.0, "LAT": 55.0, "DELAY_S": 200}\n'
                '{"ID": 0, "TS": 10, "UPDATE_TS": 10, "BATCH": 1, "STATE": 0, '
                '"LON": 0.0, "LAT": 0.0, "DELAY_S": null}\n', encoding="utf-8")
            rects = tmp / "r.csv"
            rects.write_text("rect:VARSIZED:NOT_NULLABLE,west:FLOAT64:NOT_NULLABLE,"
                             "east:FLOAT64:NOT_NULLABLE,south:FLOAT64:NOT_NULLABLE,"
                             "north:FLOAT64:NOT_NULLABLE\nR,10,20,50,60\n", encoding="utf-8")
            latest_by.main([str(stream), str(rects), "--out", str(tmp / "out")])
            self.assertEqual((tmp / "out" / "matches.csv").read_text(encoding="utf-8"),
                             ",".join(vbb_io.MATCHES_HEADER) + "\n1,10,R,1,true\n")
            self.assertEqual((tmp / "out" / "counts.csv").read_text(encoding="utf-8"),
                             ",".join(vbb_io.COUNTS_HEADER) + "\n1,10,R,1,1\n")


class RecordingIndex(spatial_index.SpatialIndex):
    """Wraps a ScanIndex and records calls, to check how the Replayer uses an index."""

    def __init__(self):
        self.inner = spatial_index.ScanIndex()
        self.calls = []

    def upsert(self, id, lon, lat):
        self.calls.append(("upsert", id))
        self.inner.upsert(id, lon, lat)

    def remove(self, id):
        self.calls.append(("remove", id))
        self.inner.remove(id)

    def query(self, west, east, south, north):
        self.calls.append(("query",))
        return self.inner.query(west, east, south, north)

    def size(self):
        return self.inner.size()


class ReplayerTest(unittest.TestCase):
    def replay(self, rows, rects=(RECT,)):
        index = RecordingIndex()
        replayer = latest_by.Replayer(list(rects), index)
        results = [replayer.process(r) for r in rows]
        return replayer, index, results

    def test_process_returns_result_only_at_boundaries(self):
        _, _, results = self.replay([row(1, 1, 100), boundary(1)])
        self.assertIsNone(results[0])
        self.assertEqual(results[1], ([[1, 10, "R", 1, False]], [[1, 10, "R", 1, 0]]))

    def test_ignored_version_does_not_touch_index(self):
        _, index, _ = self.replay([row(1, 1, 100), row(1, 1, 100), row(1, 1, 50)])
        self.assertEqual(index.calls, [("upsert", 1)])

    def test_non_active_row_removes_from_index(self):
        _, index, _ = self.replay([row(1, 1, 100), row(1, 2, 200, state=3)])
        self.assertEqual(index.calls, [("upsert", 1), ("remove", 1)])
        self.assertEqual(index.size(), 0)

    def test_one_query_per_rectangle_per_boundary(self):
        _, index, _ = self.replay([boundary(1), boundary(2)], rects=(RECT, OTHER))
        self.assertEqual(index.calls.count(("query",)), 4)

    def test_absent_vehicles_are_evicted_from_index(self):
        rows = [row(1, 1, 100), row(2, 1, 100), boundary(1), row(2, 2, 200), boundary(2)]
        _, index, _ = self.replay(rows)
        self.assertEqual(index.inner.points.keys(), {2})

    def test_vehicle_evicted_then_seen_again_is_reinserted(self):
        rows = [row(1, 1, 100), boundary(1), boundary(2), row(1, 3, 300), boundary(3)]
        _, index, results = self.replay(rows)
        self.assertEqual([r[1][0][3] for r in results if r is not None], [1, 0, 1])
        self.assertEqual(index.size(), 1)

    def check_future_batch_row(self, index):
        # A row of batch 2 arrives before the boundary of batch 1. It is kept and
        # indexed, but it must not be reported as current at boundary 1
        # (this needs the batch == b filter in Replayer.snapshot).
        everything = {"rect": "ALL", "west": 0.0, "east": 20.0, "south": 0.0, "north": 60.0}
        replayer = latest_by.Replayer([everything], index)
        self.assertIsNone(replayer.process(row(1, 2, 20, lon=13.0, lat=52.0, ts=20)))
        matches_1, counts_1 = replayer.process(boundary(1, ts=10))
        matches_2, counts_2 = replayer.process(boundary(2, ts=20))
        self.assertEqual(counts_1, [[1, 10, "ALL", 0, 0]])
        self.assertEqual(matches_1, [])
        self.assertEqual(counts_2, [[2, 20, "ALL", 1, 0]])
        self.assertEqual(matches_2, [[2, 20, "ALL", 1, False]])

    def test_future_batch_row_is_not_current_at_earlier_boundary_scan(self):
        self.check_future_batch_row(spatial_index.ScanIndex())

    def test_future_batch_row_is_not_current_at_earlier_boundary_grid(self):
        self.check_future_batch_row(spatial_index.GridIndex(0.01))

    def test_decreasing_boundary_is_an_error(self):
        with self.assertRaises(ValueError):
            self.replay([boundary(2), boundary(1)])

    def test_repeated_boundary_is_allowed(self):
        _, _, results = self.replay([row(1, 1, 100), boundary(1), boundary(1)])
        self.assertEqual(results[1], results[2])

    def test_evaluate_accepts_an_index(self):
        index = RecordingIndex()
        latest_by.evaluate([row(1, 1, 100), boundary(1)], [RECT], index)
        self.assertIn(("query",), index.calls)

    def test_cli_rejects_unknown_index(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            latest_by.main(["s.jsonl", "r.csv", "--out", "o", "--index", "nope"])


class CellSizeOptionTest(unittest.TestCase):
    def test_rejects_non_finite_cell_size_with_usage_and_no_traceback(self):
        for bad in ["inf", "nan"]:
            with self.subTest(cell_size=bad):
                result = subprocess.run(
                    [sys.executable, str(Path(latest_by.__file__)), "s.jsonl", "r.csv",
                     "--out", "o", "--index", "grid", "--cell-size", bad],
                    capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
                self.assertEqual(result.returncode, 2)  # argparse parser.error exit code
                self.assertIn("usage:", result.stderr)
                self.assertIn("--cell-size must be finite", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_rejects_non_finite_cell_size_in_process(self):
        for bad in ["inf", "nan"]:
            stderr = io.StringIO()
            with self.subTest(cell_size=bad), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    latest_by.main(["s.jsonl", "r.csv", "--out", "o", "--index", "grid",
                                    "--cell-size", bad])
            self.assertEqual(raised.exception.code, 2)
            self.assertIn("usage:", stderr.getvalue())

    def test_rejects_non_positive_cell_size(self):
        for bad in ["0", "-0.01"]:
            with self.subTest(cell_size=bad), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    latest_by.main(["s.jsonl", "r.csv", "--out", "o", "--index", "grid",
                                    "--cell-size", bad])


class TwinIndex(spatial_index.SpatialIndex):
    """Feeds a grid and a scan index the same operations and compares each query."""

    def __init__(self, grid):
        self.grid, self.scan = grid, spatial_index.ScanIndex()
        self.queries = 0
        self.worse = []  # queries where the grid examined more points than the scan

    def upsert(self, id, lon, lat):
        self.grid.upsert(id, lon, lat)
        self.scan.upsert(id, lon, lat)

    def remove(self, id):
        self.grid.remove(id)
        self.scan.remove(id)

    def query(self, west, east, south, north):
        before_grid, before_scan = self.grid.examined, self.scan.examined
        result = self.grid.query(west, east, south, north)
        if result != self.scan.query(west, east, south, north):
            raise AssertionError(f"grid and scan differ for {(west, east, south, north)}")
        self.queries += 1
        if self.grid.examined - before_grid > self.scan.examined - before_scan:
            self.worse.append((west, east, south, north))
        return result

    def size(self):
        return self.grid.size()


DATA = Path(os.environ.get("WP2_DATA", Path(__file__).resolve().parents[3] / "data"))


@unittest.skipUnless((DATA / "rectangles.csv").exists(), f"test data not found in {DATA}")
class RealDatasetTest(unittest.TestCase):
    """The reference implementation must reproduce the shipped reference files exactly."""

    def check(self, name, stream_file, index_name="scan", cell_size=None):
        rects = vbb_io.read_rectangles(DATA / "rectangles.csv")
        index = spatial_index.create_index(index_name, cell_size)
        matches, counts = latest_by.evaluate(vbb_io.read_stream(DATA / name / stream_file),
                                             rects, index)
        with tempfile.TemporaryDirectory() as tmp:
            for kind, header, rows in [("matches", vbb_io.MATCHES_HEADER, matches),
                                       ("counts", vbb_io.COUNTS_HEADER, counts)]:
                out = Path(tmp) / f"{kind}.csv"
                vbb_io.write_typed_csv(out, header, rows)
                want = (DATA / name / f"reference_{kind}.csv").read_bytes()
                self.assertEqual(out.read_bytes(), want, f"{name}/{stream_file} {kind}")

    def test_all_datasets_csv_and_jsonl(self):
        for name in ["S", "S_disordered", "M", "L"]:
            for stream_file in ["vbb_updates.csv", "vbb_updates.jsonl"]:
                with self.subTest(dataset=name, file=stream_file):
                    self.check(name, stream_file)

    def test_every_registered_index_on_disordered_and_large(self):
        for index_name in spatial_index.INDEXES:
            for name in ["S_disordered", "L"]:
                with self.subTest(index=index_name, dataset=name):
                    self.check(name, "vbb_updates.jsonl", index_name)

    def test_grid_all_datasets_and_cell_sizes(self):
        for cell_size in [0.001, 0.01, 0.1]:
            for name in ["S", "S_disordered", "M", "L"]:
                for stream_file in ["vbb_updates.csv", "vbb_updates.jsonl"]:
                    with self.subTest(cell_size=cell_size, dataset=name, file=stream_file):
                        self.check(name, stream_file, "grid", cell_size)

    def test_grid_examines_no_more_points_than_scan_on_L(self):
        rects = vbb_io.read_rectangles(DATA / "rectangles.csv")
        for cell_size in [0.001, 0.01, 0.1]:
            with self.subTest(cell_size=cell_size):
                twin = TwinIndex(spatial_index.GridIndex(cell_size))
                latest_by.evaluate(vbb_io.read_stream(DATA / "L" / "vbb_updates.jsonl"), rects, twin)
                self.assertGreater(twin.queries, 0)
                self.assertEqual(twin.worse, [])
                self.assertLess(twin.grid.examined, twin.scan.examined)

    def test_cli_grid_with_cell_size(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            latest_by.main([str(DATA / "S" / "vbb_updates.jsonl"), str(DATA / "rectangles.csv"),
                            "--out", tmp, "--index", "grid", "--cell-size", "0.005"])
            for kind in ["matches", "counts"]:
                self.assertEqual((Path(tmp) / f"{kind}.csv").read_bytes(),
                                 (DATA / "S" / f"reference_{kind}.csv").read_bytes())

    def test_cli_with_index_option(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            latest_by.main([str(DATA / "S" / "vbb_updates.csv"), str(DATA / "rectangles.csv"),
                            "--out", tmp, "--index", "scan"])
            self.assertEqual((Path(tmp) / "matches.csv").read_bytes(),
                             (DATA / "S" / "reference_matches.csv").read_bytes())


if __name__ == "__main__":
    unittest.main()
