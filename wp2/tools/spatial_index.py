"""Spatial indexes for the LATEST BY rectangle query.

Every index stores at most one point (lon, lat) per vehicle id and answers
closed-rectangle queries: west <= lon <= east and south <= lat <= north.

To add an index, subclass SpatialIndex and register it in INDEXES, e.g.
    INDEXES["grid"] = GridIndex
Then `latest_by.py --index grid` uses it.
"""

from abc import ABC, abstractmethod


def point_in_box(lon, lat, west, east, south, north):
    """Closed interval on all four edges."""
    return west <= lon <= east and south <= lat <= north


class SpatialIndex(ABC):
    @abstractmethod
    def upsert(self, id, lon, lat):
        """Insert id at (lon, lat), or move it there if it is already stored."""

    @abstractmethod
    def remove(self, id):
        """Remove id. Removing an id that is not stored does nothing."""

    @abstractmethod
    def query(self, west, east, south, north):
        """Return the set of ids inside the closed rectangle."""

    @abstractmethod
    def size(self):
        """Return the number of stored ids."""


class ScanIndex(SpatialIndex):
    """No index at all: every query checks every stored point."""

    def __init__(self):
        self.points = {}  # id -> (lon, lat)

    def upsert(self, id, lon, lat):
        self.points[id] = (lon, lat)

    def remove(self, id):
        self.points.pop(id, None)

    def query(self, west, east, south, north):
        return {id for id, (lon, lat) in self.points.items()
                if point_in_box(lon, lat, west, east, south, north)}

    def size(self):
        return len(self.points)


INDEXES = {
    "scan": ScanIndex,
}
