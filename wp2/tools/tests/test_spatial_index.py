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


class RegistryTest(unittest.TestCase):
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
