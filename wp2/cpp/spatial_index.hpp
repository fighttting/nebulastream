// Spatial indexes for the LATEST BY rectangle query (C++ mirror of wp2/tools/spatial_index.py).
//
// Every index stores at most one point (lon, lat) per vehicle id and answers
// closed-rectangle queries: west <= lon <= east and south <= lat <= north.
// Indexes hold no LATEST BY state; that lives in the Replayer.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

namespace wp2 {

using Id = std::uint64_t;

inline bool point_in_box(double lon, double lat, double west, double east, double south, double north) {
    return west <= lon && lon <= east && south <= lat && lat <= north;  // closed on all edges
}

// Rough size of one glibc malloc chunk for a request of n bytes (8-byte header, 16-byte alignment,
// 32-byte minimum). Used only for the memory estimate.
inline std::size_t malloc_chunk(std::size_t n) {
    return std::max<std::size_t>(32, (n + 8 + 15) & ~std::size_t{15});
}

// Approximate heap use of a libstdc++ unordered_map: bucket array plus one node per element
// (next pointer + value; assumes the hash code is not cached, true for noexcept integral-like hashes).
template <class Map>
std::size_t unordered_map_bytes(const Map& m) {
    std::size_t node = sizeof(void*) + sizeof(typename Map::value_type);
    return m.bucket_count() * sizeof(void*) + m.size() * malloc_chunk(node);
}

class SpatialIndex {
public:
    virtual ~SpatialIndex() = default;

    // Insert id at (lon, lat), or move it there if it is already stored.
    virtual void upsert(Id id, double lon, double lat) = 0;
    // Remove id. Removing an id that is not stored does nothing.
    virtual void remove(Id id) = 0;
    // Replace `out` with the ids inside the closed rectangle: no duplicates, unspecified order.
    virtual void query(double west, double east, double south, double north, std::vector<Id>& out) = 0;
    virtual std::size_t size() const = 0;
    // Approximate heap bytes owned by the index (see malloc_chunk / unordered_map_bytes).
    virtual std::size_t memory_bytes() const = 0;
    virtual std::string name() const = 0;

    std::vector<Id> query(double west, double east, double south, double north) {
        std::vector<Id> out;
        query(west, east, south, north, out);
        return out;
    }

    void reset_stats() {
        examined = 0;
        cells_visited = 0;
    }

    std::uint64_t examined = 0;       // points whose coordinates were checked by query()
    std::uint64_t cells_visited = 0;  // non-empty cells touched by query() (grid only; 0 for scan)
};

// No index at all: every query checks every stored point. Points are kept in a dense vector
// (swap-remove) so the scan baseline is a tight loop, not a hash-map walk.
class ScanIndex final : public SpatialIndex {
public:
    void upsert(Id id, double lon, double lat) override {
        auto [it, inserted] = slot_.try_emplace(id, entries_.size());
        if (inserted) {
            entries_.push_back({id, lon, lat});
        } else {
            entries_[it->second].lon = lon;
            entries_[it->second].lat = lat;
        }
    }

    void remove(Id id) override {
        auto it = slot_.find(id);
        if (it == slot_.end()) return;
        std::size_t pos = it->second;
        slot_.erase(it);
        if (pos != entries_.size() - 1) {
            entries_[pos] = entries_.back();
            slot_[entries_[pos].id] = pos;
        }
        entries_.pop_back();
    }

    using SpatialIndex::query;
    void query(double west, double east, double south, double north, std::vector<Id>& out) override {
        out.clear();
        examined += entries_.size();
        for (const Entry& e : entries_)
            if (point_in_box(e.lon, e.lat, west, east, south, north)) out.push_back(e.id);
    }

    std::size_t size() const override { return entries_.size(); }

    std::size_t memory_bytes() const override {
        return malloc_chunk(entries_.capacity() * sizeof(Entry)) + unordered_map_bytes(slot_);
    }

    std::string name() const override { return "scan"; }

private:
    struct Entry {
        Id id;
        double lon, lat;
    };
    std::vector<Entry> entries_;
    std::unordered_map<Id, std::size_t> slot_;  // id -> position in entries_
};

struct CellKey {
    std::int64_t ix, iy;
    bool operator==(const CellKey&) const = default;
};

struct CellKeyHash {
    std::size_t operator()(const CellKey& k) const noexcept {
        std::uint64_t x = static_cast<std::uint64_t>(k.ix) * 0x9E3779B97F4A7C15ULL ^ static_cast<std::uint64_t>(k.iy);
        x ^= x >> 31;
        x *= 0xBF58476D1CE4E5B9ULL;
        x ^= x >> 29;
        return static_cast<std::size_t>(x);
    }
};

// Sparse uniform grid. Only non-empty cells are stored.
//
// A point belongs to cell (floor(lon / cell_size), floor(lat / cell_size)). A query visits the cells
// whose index lies between the cells of the rectangle's corners. Cells strictly inside that index
// range are taken whole; border cells check each point exactly. Interior is decided by cell INDEX,
// which is exact under floating point because floor(x / cell_size) is monotone in x.
//
// Limits: cell_size must be finite and > 0 (else std::invalid_argument). A NaN coordinate throws
// std::invalid_argument; a coordinate whose cell index is infinite or outside int64 throws
// std::overflow_error (Python raises ValueError / OverflowError; Python's unbounded ints accept
// finite cell indexes beyond int64, this implementation does not).
class GridIndex final : public SpatialIndex {
public:
    explicit GridIndex(double cell_size = 0.01) : cell_size_(cell_size) {
        if (!std::isfinite(cell_size)) throw std::invalid_argument("cell_size must be finite");
        if (!(cell_size > 0)) throw std::invalid_argument("cell_size must be > 0");
    }

    double cell_size() const { return cell_size_; }
    std::size_t cell_count() const { return cells_.size(); }

    std::int64_t cell_index(double x) const {
        if (std::isnan(x)) throw std::invalid_argument("coordinate is NaN");
        double f = std::floor(x / cell_size_);
        // 2^63 is exactly representable; anything outside [-2^63, 2^63) does not fit int64.
        if (!(f >= -9223372036854775808.0 && f < 9223372036854775808.0))
            throw std::overflow_error("cell index does not fit int64");
        return static_cast<std::int64_t>(f);
    }

    CellKey cell_of(double lon, double lat) const { return {cell_index(lon), cell_index(lat)}; }

    void upsert(Id id, double lon, double lat) override {
        CellKey cell = cell_of(lon, lat);  // throws before anything is modified
        auto it = where_.find(id);
        if (it != where_.end()) {
            if (it->second.cell == cell) {  // same cell: only update the coordinates
                Entry& e = cells_.find(cell)->second[it->second.pos];
                e.lon = lon;
                e.lat = lat;
                return;
            }
            remove_from_cell(it->second);
            std::vector<Entry>& ids = cells_[cell];
            it->second = {cell, ids.size()};
            ids.push_back({id, lon, lat});
            return;
        }
        std::vector<Entry>& ids = cells_[cell];
        where_.emplace(id, Where{cell, ids.size()});
        ids.push_back({id, lon, lat});
    }

    void remove(Id id) override {
        auto it = where_.find(id);
        if (it == where_.end()) return;
        Where w = it->second;
        where_.erase(it);
        remove_from_cell(w);
    }

    using SpatialIndex::query;
    void query(double west, double east, double south, double north, std::vector<Id>& out) override {
        out.clear();
        CellKey lo = cell_of(west, south);
        CellKey hi = cell_of(east, north);
        __int128 nx = std::max<__int128>(0, static_cast<__int128>(hi.ix) - lo.ix + 1);
        __int128 ny = std::max<__int128>(0, static_cast<__int128>(hi.iy) - lo.iy + 1);
        __int128 range_size = (nx == 0 || ny == 0) ? 0 : nx * ny;  // fits: each factor < 2^65

        auto visit = [&](const CellKey& c, const std::vector<Entry>& entries) {
            ++cells_visited;
            if (lo.ix < c.ix && c.ix < hi.ix && lo.iy < c.iy && c.iy < hi.iy) {
                for (const Entry& e : entries) out.push_back(e.id);
                return;
            }
            examined += entries.size();
            for (const Entry& e : entries)
                if (point_in_box(e.lon, e.lat, west, east, south, north)) out.push_back(e.id);
        };

        if (range_size <= static_cast<__int128>(cells_.size())) {
            for (std::int64_t ix = lo.ix; nx > 0 && ix <= hi.ix; ++ix) {
                for (std::int64_t iy = lo.iy; ny > 0 && iy <= hi.iy; ++iy) {
                    auto c = cells_.find({ix, iy});
                    if (c != cells_.end()) visit(c->first, c->second);
                    if (iy == hi.iy) break;  // avoid ++ overflow at INT64_MAX
                }
                if (ix == hi.ix) break;
            }
        } else {
            for (const auto& [c, entries] : cells_)
                if (lo.ix <= c.ix && c.ix <= hi.ix && lo.iy <= c.iy && c.iy <= hi.iy) visit(c, entries);
        }
    }

    std::size_t size() const override { return where_.size(); }

    std::size_t memory_bytes() const override {
        std::size_t bytes = unordered_map_bytes(where_) + unordered_map_bytes(cells_);
        for (const auto& [c, entries] : cells_) bytes += malloc_chunk(entries.capacity() * sizeof(Entry));
        return bytes;
    }

    std::string name() const override { return "grid"; }

private:
    struct Entry {
        Id id;
        double lon, lat;
    };
    struct Where {
        CellKey cell;
        std::size_t pos;  // position in cells_[cell]
    };

    void remove_from_cell(Where w) {
        auto c = cells_.find(w.cell);
        std::vector<Entry>& entries = c->second;
        if (w.pos != entries.size() - 1) {
            entries[w.pos] = entries.back();
            where_.find(entries[w.pos].id)->second.pos = w.pos;
        }
        entries.pop_back();
        if (entries.empty()) cells_.erase(c);  // empty cells are deleted
    }

    double cell_size_;
    std::unordered_map<Id, Where> where_;                              // id -> cell and slot
    std::unordered_map<CellKey, std::vector<Entry>, CellKeyHash> cells_;  // non-empty cells only
};

}  // namespace wp2
