import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spatial_index  # noqa: E402


class SpatialIndexContract:
    """Tests every index must pass. Subclass with a make_index() method.

    For a new index:
        class GridIndexTest(SpatialIndexContract, unittest.TestCase):
            def make_index(self):
                return GridIndex(...)
    """

    def make_index(self):
        raise NotImplementedError

    def setUp(self):
        self.index = self.make_index()

    def test_empty(self):
        self.assertEqual(self.index.size(), 0)
        self.assertEqual(self.index.query(-180, 180, -90, 90), set())

    def test_upsert_and_query(self):
        self.index.upsert(1, 13.40, 52.52)
        self.index.upsert(2, 13.10, 52.52)
        self.assertEqual(self.index.query(13.3, 13.5, 52.4, 52.6), {1})
        self.assertEqual(self.index.size(), 2)

    def test_query_is_closed_on_every_edge(self):
        for id, (lon, lat) in enumerate([(13.0, 52.5), (14.0, 52.5), (13.5, 52.0),
                                         (13.5, 53.0), (13.0, 52.0), (14.0, 53.0)], start=1):
            self.index.upsert(id, lon, lat)
        self.assertEqual(self.index.query(13.0, 14.0, 52.0, 53.0), {1, 2, 3, 4, 5, 6})

    def test_just_outside_is_excluded(self):
        for id, (lon, lat) in enumerate([(12.999, 52.5), (14.001, 52.5),
                                         (13.5, 51.999), (13.5, 53.001)], start=1):
            self.index.upsert(id, lon, lat)
        self.assertEqual(self.index.query(13.0, 14.0, 52.0, 53.0), set())

    def test_upsert_moves_existing_id(self):
        self.index.upsert(1, 13.40, 52.52)
        self.index.upsert(1, 13.10, 52.52)
        self.assertEqual(self.index.query(13.3, 13.5, 52.4, 52.6), set())
        self.assertEqual(self.index.query(13.0, 13.2, 52.4, 52.6), {1})
        self.assertEqual(self.index.size(), 1)

    def test_remove(self):
        self.index.upsert(1, 13.40, 52.52)
        self.index.remove(1)
        self.assertEqual(self.index.size(), 0)
        self.assertEqual(self.index.query(13.3, 13.5, 52.4, 52.6), set())

    def test_remove_unknown_id_does_nothing(self):
        self.index.upsert(1, 13.40, 52.52)
        self.index.remove(99)
        self.assertEqual(self.index.size(), 1)

    def test_query_returns_a_set(self):
        self.index.upsert(1, 13.40, 52.52)
        self.assertIsInstance(self.index.query(13.3, 13.5, 52.4, 52.6), set)


class ScanIndexTest(SpatialIndexContract, unittest.TestCase):
    def make_index(self):
        return spatial_index.ScanIndex()


class ScanExaminedTest(unittest.TestCase):
    def test_every_query_examines_every_point(self):
        index = spatial_index.ScanIndex()
        for id in range(1, 6):
            index.upsert(id, float(id), 0.0)
        index.query(0, 1, 0, 1)
        index.query(100, 101, 0, 1)
        self.assertEqual(index.examined, 10)
        index.reset_stats()
        self.assertEqual(index.examined, 0)


class GridIndexTest(SpatialIndexContract, unittest.TestCase):
    def make_index(self):
        return spatial_index.GridIndex(0.01)


class GridIndexSmallCellsTest(SpatialIndexContract, unittest.TestCase):
    def make_index(self):
        return spatial_index.GridIndex(1e-7)


class GridIndexLargeCellsTest(SpatialIndexContract, unittest.TestCase):
    def make_index(self):
        return spatial_index.GridIndex(1000.0)


class GridSpecificTest(unittest.TestCase):
    def test_default_cell_size(self):
        self.assertEqual(spatial_index.GridIndex().cell_size, 0.01)

    def test_invalid_cell_size(self):
        for bad in [0, -0.01]:
            with self.subTest(cell_size=bad), self.assertRaises(ValueError):
                spatial_index.GridIndex(bad)

    def test_non_finite_cell_size(self):
        for bad in [float("inf"), float("-inf"), float("nan")]:
            with self.subTest(cell_size=bad), self.assertRaises(ValueError):
                spatial_index.GridIndex(bad)

    def test_tiny_cell_size_is_accepted_without_lower_bound(self):
        # Documented limitation: only non-finite and non-positive sizes are rejected.
        grid = spatial_index.GridIndex(5e-324)
        with self.assertRaises(OverflowError):
            grid.upsert(1, 13.4, 52.0)

    def test_non_finite_coordinates(self):
        # Documented: GridIndex rejects them, ScanIndex accepts them.
        for lon, error in [(float("nan"), ValueError), (float("inf"), OverflowError)]:
            with self.subTest(lon=lon):
                with self.assertRaises(error):
                    spatial_index.GridIndex(0.01).upsert(1, lon, 52.0)
                scan = spatial_index.ScanIndex()
                scan.upsert(1, lon, 52.0)
                self.assertEqual(scan.size(), 1)

    def test_cell_uses_floor(self):
        grid = spatial_index.GridIndex(0.5)
        self.assertEqual(grid.cell_of(1.2, 0.7), (2, 1))
        self.assertEqual(grid.cell_of(-0.1, -1.6), (-1, -4))

    def test_move_within_cell_only_updates_coordinates(self):
        grid = spatial_index.GridIndex(1.0)
        grid.upsert(1, 0.2, 0.2)
        cells_before = {c: set(ids) for c, ids in grid.cells.items()}
        grid.upsert(1, 0.8, 0.8)
        self.assertEqual(grid.cells, cells_before)
        self.assertEqual(grid.points[1], (0.8, 0.8, (0, 0)))
        self.assertEqual(grid.query(0.5, 1.5, 0.5, 1.5), {1})   # border cell checks new coords
        self.assertEqual(grid.query(-0.5, 0.5, -0.5, 0.5), set())

    def test_move_across_cells(self):
        grid = spatial_index.GridIndex(1.0)
        grid.upsert(1, 0.5, 0.5)
        grid.upsert(2, 0.6, 0.6)
        grid.upsert(1, 3.5, 0.5)
        self.assertEqual(grid.cells, {(0, 0): {2}, (3, 0): {1}})
        self.assertEqual(grid.query(3, 4, 0, 1), {1})
        self.assertEqual(grid.size(), 2)

    def test_empty_cell_is_removed(self):
        grid = spatial_index.GridIndex(1.0)
        grid.upsert(1, 0.5, 0.5)
        grid.upsert(1, 5.5, 5.5)      # moved away
        self.assertNotIn((0, 0), grid.cells)
        grid.remove(1)
        self.assertEqual(grid.cells, {})
        self.assertEqual(grid.points, {})

    def test_negative_coordinates(self):
        grid = spatial_index.GridIndex(0.01)
        grid.upsert(1, -0.005, -0.005)
        grid.upsert(2, -73.98, -40.7)
        self.assertEqual(grid.points[1][2], (-1, -1))
        self.assertEqual(grid.query(-0.01, 0.0, -0.01, 0.0), {1})
        self.assertEqual(grid.query(-74, -73.9, -41, -40.6), {2})
        self.assertEqual(grid.query(0.0, 1.0, 0.0, 1.0), set())

    def test_points_exactly_on_cell_edges(self):
        # 0.5 is exact in binary, so these points lie exactly on cell edges.
        grid = spatial_index.GridIndex(0.5)
        edge_points = {1: (1.0, 1.0), 2: (1.5, 1.0), 3: (1.0, 1.5), 4: (1.5, 1.5), 5: (2.0, 2.0)}
        for id, (lon, lat) in edge_points.items():
            grid.upsert(id, lon, lat)
        self.assertEqual(grid.query(1.0, 1.5, 1.0, 1.5), {1, 2, 3, 4})
        self.assertEqual(grid.query(1.0, 2.0, 1.0, 2.0), {1, 2, 3, 4, 5})
        self.assertEqual(grid.query(1.5, 1.5, 1.5, 1.5), {4})   # degenerate rectangle
        self.assertEqual(grid.query(1.5000001, 2.0, 1.0, 2.0), {5})

    def test_inexact_decimal_edges_match_scan(self):
        # 13.4 / 0.01 is not exact in binary; grid and scan must still agree.
        grid, scan = spatial_index.GridIndex(0.01), spatial_index.ScanIndex()
        for id, lon in enumerate([13.39, 13.4, 13.41, 13.42, 13.43], start=1):
            for index in (grid, scan):
                index.upsert(id, lon, 52.52)
        for west, east in [(13.4, 13.42), (13.39, 13.43), (13.41, 13.41), (13.405, 13.415)]:
            self.assertEqual(grid.query(west, east, 52.52, 52.52), scan.query(west, east, 52.52, 52.52))

    def test_rectangle_covering_everything(self):
        grid = spatial_index.GridIndex(0.01)
        for id in range(1, 101):
            grid.upsert(id, -179 + id * 3.5, -89 + id * 1.7)
        self.assertEqual(grid.query(-180, 180, -90, 90), set(range(1, 101)))

    def test_inverted_rectangle_is_empty(self):
        grid = spatial_index.GridIndex(0.01)
        grid.upsert(1, 13.4, 52.5)
        self.assertEqual(grid.query(14, 13, 52, 53), set())
        self.assertEqual(grid.query(13, 14, 53, 52), set())

    def test_interior_cells_are_not_examined(self):
        grid = spatial_index.GridIndex(1.0)
        grid.upsert(1, 1.5, 1.5)   # cell (1, 1): interior of the 0..2 x 0..2 index range
        grid.upsert(2, 0.5, 0.5)   # cell (0, 0): border
        self.assertEqual(grid.query(0.2, 2.8, 0.2, 2.8), {1, 2})
        self.assertEqual(grid.examined, 1)
        grid.reset_stats()
        self.assertEqual(grid.examined, 0)

    def test_both_cell_iteration_strategies(self):
        grid = spatial_index.GridIndex(1.0)
        for id in range(1, 6):
            grid.upsert(id, id + 0.5, 0.5)
        self.assertEqual(grid.query(1, 3, 0, 1), {1, 2})        # range (6 cells) > 5 cells: iterate cells
        self.assertEqual(grid.query(2.0, 2.9, 0.1, 0.9), {2})   # range (1 cell) <= 5 cells: iterate range

    def test_very_small_cells_each_point_in_own_cell(self):
        grid = spatial_index.GridIndex(1e-9)
        grid.upsert(1, 13.4, 52.5)
        grid.upsert(2, 13.400001, 52.5)
        self.assertEqual(len(grid.cells), 2)
        self.assertEqual(grid.query(13.3, 13.5, 52.4, 52.6), {1, 2})

    def test_very_large_cells_examine_everything(self):
        grid = spatial_index.GridIndex(1000.0)
        for id in range(1, 11):
            grid.upsert(id, 13 + id / 10, 52.5)
        self.assertEqual(len(grid.cells), 1)
        self.assertEqual(grid.query(13.15, 13.55, 52, 53), {2, 3, 4, 5})
        self.assertEqual(grid.examined, 10)


class GridDifferentialTest(unittest.TestCase):
    """Random operations on GridIndex and ScanIndex must give identical answers."""

    def coordinate(self, rng, cell_size):
        kind = rng.random()
        if kind < 0.3:  # exactly on a grid line
            return rng.randint(-20, 20) * cell_size
        if kind < 0.4:  # a short decimal, as in the real data
            return round(rng.uniform(-2, 2), 2)
        return rng.uniform(-2, 2)

    def test_random_operations(self):
        for seed in range(20):
            for cell_size in [0.001, 0.01, 0.1, 0.25, 0.3, 5.0]:
                with self.subTest(seed=seed, cell_size=cell_size):
                    self.run_random(seed, cell_size)

    def run_random(self, seed, cell_size):
        rng = random.Random(seed)
        grid, scan = spatial_index.GridIndex(cell_size), spatial_index.ScanIndex()
        for _ in range(300):
            op = rng.random()
            id = rng.randint(1, 40)
            if op < 0.5:
                lon, lat = self.coordinate(rng, cell_size), self.coordinate(rng, cell_size)
                grid.upsert(id, lon, lat)
                scan.upsert(id, lon, lat)
            elif op < 0.65:
                grid.remove(id)
                scan.remove(id)
            else:
                xs = sorted([self.coordinate(rng, cell_size), self.coordinate(rng, cell_size)])
                ys = sorted([self.coordinate(rng, cell_size), self.coordinate(rng, cell_size)])
                if rng.random() < 0.05:
                    xs.reverse()  # occasionally an inverted (empty) rectangle
                self.assertEqual(grid.query(xs[0], xs[1], ys[0], ys[1]),
                                 scan.query(xs[0], xs[1], ys[0], ys[1]))
            self.assertEqual(grid.size(), scan.size())
            self.assertEqual(sum(len(ids) for ids in grid.cells.values()), grid.size())
            self.assertNotIn(set(), grid.cells.values())


class RegistryTest(unittest.TestCase):
    def test_grid_is_registered(self):
        self.assertIs(spatial_index.INDEXES["grid"], spatial_index.GridIndex)

    def test_create_index_passes_cell_size_to_grid_only(self):
        self.assertEqual(spatial_index.create_index("grid", 0.1).cell_size, 0.1)
        self.assertEqual(spatial_index.create_index("grid").cell_size, 0.01)
        self.assertIsInstance(spatial_index.create_index("scan", 0.1), spatial_index.ScanIndex)

    def test_every_registered_index_is_a_spatial_index(self):
        for name, cls in spatial_index.INDEXES.items():
            with self.subTest(name=name):
                self.assertIsInstance(cls(), spatial_index.SpatialIndex)

    def test_scan_is_registered(self):
        self.assertIs(spatial_index.INDEXES["scan"], spatial_index.ScanIndex)

    def test_abstract_index_cannot_be_created(self):
        with self.assertRaises(TypeError):
            spatial_index.SpatialIndex()


if __name__ == "__main__":
    unittest.main()
