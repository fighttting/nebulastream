import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import latest_by  # noqa: E402
import scale_data  # noqa: E402
import vbb_io  # noqa: E402


def raw(id, batch, update_ts, state=1, lon=13.4, lat=52.5, delay=0):
    return {"ID": id, "TS": batch * 10, "UPDATE_TS": update_ts, "BATCH": batch, "STATE": state,
            "LON": lon if state == 1 else 0.0, "LAT": lat if state == 1 else 0.0,
            "DELAY_S": delay}


def boundary(batch):
    return {"ID": 0, "TS": batch * 10, "UPDATE_TS": batch * 10, "BATCH": batch, "STATE": 0,
            "LON": 0.0, "LAT": 0.0, "DELAY_S": None}


# 3 vehicles (ids 50, 70, 90), 3 batches, one stale row and one unknown delay.
SMALL = [
    raw(70, 1, 100, lon=13.30, lat=52.40), raw(50, 1, 100, lon=13.50, lat=52.60, delay=300),
    raw(90, 1, 90, state=3, delay=None), boundary(1),
    raw(50, 2, 200, lon=13.51, lat=52.61), raw(70, 2, 200, lon=13.31, lat=52.41),
    raw(90, 2, 200, lon=13.40, lat=52.50), boundary(2),
    raw(90, 3, 300, lon=13.41, lat=52.51), raw(50, 1, 100, lon=13.50, lat=52.60),  # late copy
    boundary(3),
]


def scale(raws=SMALL, target=7, mode="dense", seed=42, jitter=0.001):
    plan = scale_data.Plan(raws, target, mode, seed, jitter)
    return plan, list(scale_data.generate(raws, plan))


def vehicle_ids(rows):
    return {r["ID"] for r in rows if r["ID"] != 0}


class PlanTest(unittest.TestCase):
    def test_number_of_copies_rounds_up(self):
        self.assertEqual(scale_data.Plan(SMALL, 3).copies, 1)
        self.assertEqual(scale_data.Plan(SMALL, 4).copies, 2)
        self.assertEqual(scale_data.Plan(SMALL, 7).copies, 3)

    def test_target_limits(self):
        for bad in [0, -1, scale_data.MAX_VEHICLES + 1]:
            with self.subTest(target=bad), self.assertRaises(ValueError):
                scale_data.Plan(SMALL, bad)

    def test_copy_zero_is_not_moved(self):
        for mode in ["dense", "spread"]:
            self.assertEqual(scale_data.Plan(SMALL, 9, mode).offsets[0], (0.0, 0.0))

    def test_dense_offsets_within_jitter(self):
        plan = scale_data.Plan(SMALL, 300, "dense", jitter_deg=0.001)
        self.assertTrue(all(abs(dx) <= 0.001 and abs(dy) <= 0.001 for dx, dy in plan.offsets))
        self.assertGreater(len(set(plan.offsets)), 90)  # copies really are moved apart

    def test_spread_offsets_within_half_bbox(self):
        plan = scale_data.Plan(SMALL, 300, "spread")
        west, east, south, north = 13.30, 13.51, 52.40, 52.61  # active rows of SMALL
        self.assertTrue(all(abs(dx) <= (east - west) / 2 + 1e-9 and abs(dy) <= (north - south) / 2 + 1e-9
                            for dx, dy in plan.offsets))
        self.assertGreater(max(abs(dx) for dx, _ in plan.offsets), 0.05)


class IdTest(unittest.TestCase):
    def test_vehicle_count_equals_target(self):
        for target in [1, 2, 3, 4, 7, 9, 10]:
            with self.subTest(target=target):
                self.assertEqual(len(vehicle_ids(scale(target=target)[1])), target)

    def test_ids_unique_non_zero_and_in_range(self):
        plan, rows = scale(target=8)  # 3 copies, the last one keeps 2 of 3 vehicles
        ids = vehicle_ids(rows)
        self.assertEqual(len(ids), 8)
        self.assertTrue(ids <= set(range(1, 10)))
        self.assertTrue(set(range(1, 7)) <= ids)  # full copies 0 and 1

    def test_full_copies_give_ids_one_to_n(self):
        self.assertEqual(vehicle_ids(scale(target=9)[1]), set(range(1, 10)))

    def test_new_ids_never_collide_with_each_other(self):
        plan, _ = scale(target=9)
        new = [plan.new_id(c, o) for c in range(plan.copies) for o in plan.rank]
        self.assertEqual(len(new), len(set(new)))

    def test_each_new_id_comes_from_one_original_vehicle(self):
        origin = {}
        plan, rows = scale(target=9)
        positions = {}
        for r in rows:
            if r["ID"] != 0:
                key = (r["BATCH"], r["UPDATE_TS"], r["STATE"])
                positions.setdefault(r["ID"], set()).add(key)
        # copies of the same original have identical (batch, update_ts, state) histories
        for copy in range(plan.copies):
            for original, rank in plan.rank.items():
                origin[copy * 3 + rank + 1] = original
        for new_id, hist in positions.items():
            same = [i for i, o in origin.items() if o == origin[new_id]]
            self.assertTrue(all(positions[i] == hist for i in same))

    def test_ids_fit_uint64(self):
        _, rows = scale(target=10)
        self.assertTrue(all(0 <= r["ID"] < 2 ** 64 for r in rows))


class StreamShapeTest(unittest.TestCase):
    def test_exactly_one_boundary_per_batch_and_batches_contiguous(self):
        _, rows = scale(target=9)
        self.assertEqual([r["BATCH"] for r in rows if r["ID"] == 0], [1, 2, 3])
        # every row lies between the previous boundary and the boundary of its own piece,
        # i.e. pieces are not mixed (the late batch-1 row stays in piece 3, as in the input)
        piece, pieces = [], []
        for r in rows:
            if r["ID"] == 0:
                pieces.append(piece)
                piece = []
            else:
                piece.append(r)
        self.assertEqual([len(p) for p in pieces], [9, 9, 6])

    def test_order_inside_each_copy_is_the_input_order(self):
        plan, rows = scale(target=9)
        for copy in range(plan.copies):
            ids = {plan.new_id(copy, o): o for o in plan.rank}
            copy_rows = [r for r in rows if r["ID"] in ids or r["ID"] == 0]
            originals = [dict(r, ID=ids.get(r["ID"], 0), LON=None, LAT=None) for r in copy_rows]
            self.assertEqual(originals, [dict(r, LON=None, LAT=None) for r in SMALL])

    def test_unchanged_fields(self):
        _, rows = scale(target=9)
        fields = ["TS", "UPDATE_TS", "BATCH", "STATE", "DELAY_S"]
        expected = [tuple(r[f] for f in fields) for r in SMALL if r["ID"] != 0]
        got = [tuple(r[f] for f in fields) for r in rows if r["ID"] != 0]
        self.assertEqual(sorted(set(got), key=str), sorted(set(expected), key=str))

    def test_same_offset_for_all_rows_of_a_copy(self):
        plan, rows = scale(target=9, mode="spread")
        for copy in range(plan.copies):
            dlon, dlat = plan.offsets[copy]
            ids = {plan.new_id(copy, o) for o in plan.rank}
            copy_active = [r for r in rows if r["ID"] in ids and r["STATE"] == 1]
            input_active = [r for r in SMALL if r["ID"] != 0 and r["STATE"] == 1]
            self.assertEqual(len(copy_active), len(input_active))
            for c, o in zip(copy_active, input_active):
                self.assertAlmostEqual(c["LON"] - o["LON"], dlon, places=9)
                self.assertAlmostEqual(c["LAT"] - o["LAT"], dlat, places=9)

    def test_inactive_rows_keep_zero_position(self):
        _, rows = scale(target=9, mode="spread")
        self.assertTrue(all((r["LON"], r["LAT"]) == (0.0, 0.0) for r in rows if r["STATE"] != 1))

    def test_keys_are_kept(self):
        _, rows = scale(target=4)
        self.assertTrue(all(list(r) == list(SMALL[0]) for r in rows))

    def test_truncated_copy_keeps_whole_vehicles(self):
        plan, rows = scale(target=4)  # copy 1 keeps one vehicle
        kept = next(iter(plan.last_copy_ids))
        new_id = plan.new_id(1, kept)
        self.assertEqual(sum(r["ID"] == new_id for r in rows), sum(r["ID"] == kept for r in SMALL))

    def test_scaled_query_result_is_copies_of_input_result(self):
        # With no offset, every copy is current exactly when its original is.
        rect = {"rect": "R", "west": 13.0, "east": 14.0, "south": 52.0, "north": 53.0}
        _, base = latest_by.evaluate([scale_data.lower(r) for r in SMALL], [rect])
        _, rows = scale(target=9, jitter=0.0)
        _, scaled = latest_by.evaluate([scale_data.lower(r) for r in rows], [rect])
        self.assertEqual([c[3] * 3 for c in base], [c[3] for c in scaled])
        self.assertEqual([c[4] * 3 for c in base], [c[4] for c in scaled])


class DeterminismTest(unittest.TestCase):
    def test_same_seed_same_output(self):
        for mode in ["dense", "spread"]:
            self.assertEqual(scale(target=8, mode=mode, seed=7)[1], scale(target=8, mode=mode, seed=7)[1])

    def test_different_seed_different_output(self):
        self.assertNotEqual(scale(target=8, seed=1)[1], scale(target=8, seed=2)[1])


class MainTest(unittest.TestCase):
    def run_main(self, tmp, *extra):
        src = Path(tmp) / "in.jsonl"
        src.write_text("".join(json.dumps(r) + "\n" for r in SMALL), encoding="utf-8")
        rects = Path(tmp) / "r.csv"
        rects.write_text("rect:VARSIZED:NOT_NULLABLE,west:FLOAT64:NOT_NULLABLE,east:FLOAT64:NOT_NULLABLE,"
                         "south:FLOAT64:NOT_NULLABLE,north:FLOAT64:NOT_NULLABLE\r\nR,13,14,52,53\r\n",
                         encoding="utf-8")
        out = Path(tmp) / "out.jsonl"
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = scale_data.main(["--input", str(src), "--output", str(out),
                                    "--rectangles", str(rects), *extra])
        return code, out, stdout.getvalue()

    def test_writes_jsonl_and_statistics(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, text = self.run_main(tmp, "--target-vehicles", "9")
            self.assertEqual(code, 0)
            rows = list(vbb_io.read_stream(out))
            self.assertEqual(len({r["id"] for r in rows if r["id"]}), 9)
            self.assertIn("vehicles: 9", text)
            self.assertIn("rows (without boundaries): 24", text)
            self.assertIn("batches: 3", text)
            self.assertIn("rows per batch: min 6, max 9, mean 8.0", text)
            # current per batch in the input: 2, 3, 1 (the late batch-1 row is ignored); x3 copies
            self.assertIn("R: min 3, max 9, mean 6.0", text)

    def test_same_seed_same_file_bytes(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            out_a = self.run_main(a, "--target-vehicles", "8", "--mode", "spread")[1]
            out_b = self.run_main(b, "--target-vehicles", "8", "--mode", "spread")[1]
            self.assertEqual(out_a.read_bytes(), out_b.read_bytes())

    def test_rejects_more_than_100k(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.run_main(tmp, "--target-vehicles", "100001")


DATA = Path(os.environ.get("WP2_DATA", Path(__file__).resolve().parents[3] / "data"))


@unittest.skipUnless((DATA / "L" / "vbb_updates.jsonl").exists(), f"test data not found in {DATA}")
class RealDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raws = scale_data.read_raw_jsonl(DATA / "L" / "vbb_updates.jsonl")

    def test_target_below_and_above_input_size(self):
        for target in [1000, 6000]:
            with self.subTest(target=target):
                plan, rows = scale(self.raws, target, "spread")
                self.assertEqual(len(vehicle_ids(rows)), target)
                boundaries = [r["BATCH"] for r in rows if r["ID"] == 0]
                self.assertEqual(len(boundaries), len(set(boundaries)))
                self.assertEqual(boundaries,
                                 [r["BATCH"] for r in self.raws if r["ID"] == 0])

    def test_one_copy_with_full_target_reproduces_input(self):
        plan, rows = scale(self.raws, plan_size := len(vehicle_ids(self.raws)))
        self.assertEqual(plan.copies, 1)
        rank = plan.rank
        restored = [dict(r, ID=0 if r["ID"] == 0 else sorted(rank)[r["ID"] - 1]) for r in rows]
        self.assertEqual(restored, self.raws)
        self.assertEqual(plan_size, 2674)


if __name__ == "__main__":
    unittest.main()
