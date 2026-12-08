// LATEST BY replay (C++ mirror of Replayer in wp2/tools/latest_by.py).
//
// Per id keep the row with the greatest version (update_ts, batch); equal or older versions are
// ignored. At the boundary row (id == 0) of batch b: evict indexed ids whose kept batch < b, then per
// rectangle query the index and keep only ids whose kept batch == b. Late = delay_s known and > 180.
// All state logic lives here; the index only sees upsert/remove/query.
#pragma once

#include <chrono>
#include <cstdint>
#include <map>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "spatial_index.hpp"

namespace wp2 {

constexpr std::uint64_t ACTIVE_STATE = 1;
constexpr std::int64_t LATE_THRESHOLD_S = 180;

struct Row {
    Id id = 0;
    std::uint64_t ts = 0, update_ts = 0, batch = 0, state = 0;
    double lon = 0, lat = 0;
    bool has_delay = false;  // false: DELAY_S is null (unknown)
    std::int64_t delay_s = 0;
};

struct Rect {
    std::string name;
    double west, east, south, north;
};

struct Match {
    std::uint64_t batch, ts;
    std::size_t rect;  // position in the rectangle list
    Id id;
    bool late;
};

struct Count {
    std::uint64_t batch, ts;
    std::size_t rect;
    std::uint64_t vehicles, late;
};

struct OpStats {
    std::uint64_t upserts = 0, removes = 0, queries = 0;
    std::uint64_t upsert_ns = 0, remove_ns = 0, query_ns = 0;  // only filled when timing is on
    std::size_t peak_size = 0;
};

class Replayer {
public:
    // timing: wrap each index call in steady_clock reads (adds overhead; use a separate untimed
    // run for total time).
    Replayer(const std::vector<Rect>& rects, SpatialIndex& index, bool timing = false)
        : rects_(rects), index_(index), timing_(timing) {}

    // Feed one row. At a boundary, appends that snapshot's results to matches/counts.
    void process(const Row& row, std::vector<Match>& matches, std::vector<Count>& counts) {
        if (row.id == 0)
            snapshot(row, matches, counts);
        else
            update(row);
    }

    const OpStats& stats() const { return stats_; }

private:
    struct Kept {
        std::uint64_t update_ts, batch, state;
        bool has_delay;
        std::int64_t delay_s;
        bool late() const { return has_delay && delay_s > LATE_THRESHOLD_S; }
    };

    using Clock = std::chrono::steady_clock;
    static std::uint64_t ns_since(Clock::time_point t0) {
        return static_cast<std::uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - t0).count());
    }

    void index_upsert(Id id, double lon, double lat) {
        ++stats_.upserts;
        if (timing_) {
            auto t0 = Clock::now();
            index_.upsert(id, lon, lat);
            stats_.upsert_ns += ns_since(t0);
        } else {
            index_.upsert(id, lon, lat);
        }
        if (index_.size() > stats_.peak_size) stats_.peak_size = index_.size();
    }

    void index_remove(Id id) {
        ++stats_.removes;
        if (timing_) {
            auto t0 = Clock::now();
            index_.remove(id);
            stats_.remove_ns += ns_since(t0);
        } else {
            index_.remove(id);
        }
    }

    void index_query(const Rect& r) {
        ++stats_.queries;
        if (timing_) {
            auto t0 = Clock::now();
            index_.query(r.west, r.east, r.south, r.north, found_);
            stats_.query_ns += ns_since(t0);
        } else {
            index_.query(r.west, r.east, r.south, r.north, found_);
        }
    }

    // Keep row if it is strictly newer than the kept row for its id.
    void update(const Row& row) {
        auto it = kept_.find(row.id);
        if (it != kept_.end()) {
            const Kept& old = it->second;
            if (row.update_ts < old.update_ts || (row.update_ts == old.update_ts && row.batch <= old.batch)) return;
            auto b = indexed_by_batch_.find(old.batch);
            if (b != indexed_by_batch_.end()) b->second.erase(row.id);
        }
        kept_[row.id] = Kept{row.update_ts, row.batch, row.state, row.has_delay, row.delay_s};
        if (row.state == ACTIVE_STATE) {
            index_upsert(row.id, row.lon, row.lat);
            indexed_by_batch_[row.batch].insert(row.id);
        } else {
            index_remove(row.id);
        }
    }

    // Remove ids whose kept row is older than batch: they can never be current again.
    void evict_before(std::uint64_t batch) {
        while (!indexed_by_batch_.empty() && indexed_by_batch_.begin()->first < batch) {
            for (Id id : indexed_by_batch_.begin()->second) index_remove(id);
            indexed_by_batch_.erase(indexed_by_batch_.begin());
        }
    }

    void snapshot(const Row& boundary, std::vector<Match>& matches, std::vector<Count>& counts) {
        const std::uint64_t batch = boundary.batch, ts = boundary.ts;
        if (has_boundary_ && batch < last_boundary_)
            throw std::runtime_error("boundary of batch " + std::to_string(batch) + " arrived after batch " +
                                     std::to_string(last_boundary_));
        has_boundary_ = true;
        last_boundary_ = batch;
        evict_before(batch);

        for (std::size_t r = 0; r < rects_.size(); ++r) {
            index_query(rects_[r]);
            inside_.clear();
            for (Id id : found_)
                if (kept_.find(id)->second.batch == batch) inside_.push_back(id);
            std::sort(inside_.begin(), inside_.end());
            std::uint64_t late = 0;
            for (Id id : inside_) {
                bool l = kept_.find(id)->second.late();
                late += l;
                matches.push_back({batch, ts, r, id, l});
            }
            counts.push_back({batch, ts, r, inside_.size(), late});
        }
    }

    const std::vector<Rect>& rects_;
    SpatialIndex& index_;
    bool timing_;
    OpStats stats_;
    std::unordered_map<Id, Kept> kept_;  // id -> newest version seen so far
    std::map<std::uint64_t, std::unordered_set<Id>> indexed_by_batch_;  // batch -> indexed ids of that batch
    bool has_boundary_ = false;
    std::uint64_t last_boundary_ = 0;
    std::vector<Id> found_, inside_;  // reused buffers
};

}  // namespace wp2
