"""Spatial indexes for the LATEST BY rectangle query.

Every index stores at most one point (lon, lat) per vehicle id and answers
closed-rectangle queries: west <= lon <= east and south <= lat <= north.

To add an index, subclass SpatialIndex and register it in INDEXES, e.g.
    INDEXES["grid"] = GridIndex
Then `latest_by.py --index grid` uses it.
"""

import math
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
    """No index at all: every query checks every stored point.

    Accepts any float coordinates, including NaN and +-inf (a NaN point is
    never inside a rectangle). GridIndex rejects non-finite coordinates.
    """

    def __init__(self):
        self.points = {}  # id -> (lon, lat)
        self.examined = 0  # points whose coordinates were checked by query()

    def reset_stats(self):
        self.examined = 0

    def upsert(self, id, lon, lat):
        self.points[id] = (lon, lat)

    def remove(self, id):
        self.points.pop(id, None)

    def query(self, west, east, south, north):
        self.examined += len(self.points)
        return {id for id, (lon, lat) in self.points.items()
                if point_in_box(lon, lat, west, east, south, north)}

    def size(self):
        return len(self.points)


class GridIndex(SpatialIndex):
    """Sparse uniform grid. Only non-empty cells are stored, so no bounding box is needed.

    A point belongs to cell (floor(lon / cell_size), floor(lat / cell_size)).
    A query visits the cells whose index lies between the cells of the
    rectangle's corners. Cells strictly inside that index range are taken
    whole; border cells check each point exactly.

    Interior is decided by cell INDEX, never by comparing cell corner
    coordinates. Because floor(x / cell_size) is monotone in x, a point in a
    cell with index strictly greater than floor(west / cell_size) has
    lon >= west exactly, even under floating point.

    Limits:
      * Coordinates must be finite. GridIndex rejects NaN and +-inf
        coordinates (math.floor raises ValueError for NaN and OverflowError
        for +-inf); ScanIndex accepts them.
      * cell_size must be finite and > 0 (NaN, inf, 0 and negative values raise
        ValueError). There is no numeric lower bound: an extremely small cell
        size (e.g. 5e-324) makes coordinate / cell_size overflow to inf even
        for ordinary coordinates, and upsert then raises OverflowError.
    """

    def __init__(self, cell_size=0.01):
        if not math.isfinite(cell_size):
            raise ValueError(f"cell_size must be finite, got {cell_size}")
        if not cell_size > 0:
            raise ValueError(f"cell_size must be > 0, got {cell_size}")
        self.cell_size = cell_size
        self.points = {}  # id -> (lon, lat, cell)
        self.cells = {}   # cell -> set of ids; empty cells are deleted
        self.examined = 0  # points whose coordinates were checked by query()

    def reset_stats(self):
        self.examined = 0

    def cell_of(self, lon, lat):
        return (math.floor(lon / self.cell_size), math.floor(lat / self.cell_size))

    def upsert(self, id, lon, lat):
        cell = self.cell_of(lon, lat)
        old = self.points.get(id)
        if old is not None and old[2] != cell:
            self._remove_from_cell(id, old[2])
        if old is None or old[2] != cell:
            self.cells.setdefault(cell, set()).add(id)
        self.points[id] = (lon, lat, cell)

    def remove(self, id):
        old = self.points.pop(id, None)
        if old is not None:
            self._remove_from_cell(id, old[2])

    def _remove_from_cell(self, id, cell):
        ids = self.cells[cell]
        ids.discard(id)
        if not ids:
            del self.cells[cell]

    def query(self, west, east, south, north):
        ix0, iy0 = self.cell_of(west, south)
        ix1, iy1 = self.cell_of(east, north)
        range_size = max(0, ix1 - ix0 + 1) * max(0, iy1 - iy0 + 1)
        if range_size <= len(self.cells):
            candidates = ((ix, iy) for ix in range(ix0, ix1 + 1) for iy in range(iy0, iy1 + 1))
        else:
            candidates = (c for c in self.cells if ix0 <= c[0] <= ix1 and iy0 <= c[1] <= iy1)

        found = set()
        for cell in candidates:
            ids = self.cells.get(cell)
            if not ids:
                continue
            ix, iy = cell
            if ix0 < ix < ix1 and iy0 < iy < iy1:
                found |= ids
                continue
            self.examined += len(ids)
            for id in ids:
                lon, lat, _ = self.points[id]
                if point_in_box(lon, lat, west, east, south, north):
                    found.add(id)
        return found

    def size(self):
        return len(self.points)


INDEXES = {
    "scan": ScanIndex,
    "grid": GridIndex,
}


def create_index(name, cell_size=None):
    """Create a registered index. cell_size is passed only to indexes that use it."""
    cls = INDEXES[name]
    if cls is GridIndex and cell_size is not None:
        return cls(cell_size)
    return cls()
