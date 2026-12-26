/*
    Licensed under the Apache License, Version 2.0 (the "License");
    you may not use this file except in compliance with the License.
    You may obtain a copy of the License at

        https://www.apache.org/licenses/LICENSE-2.0

    Unless required by applicable law or agreed to in writing, software
    distributed under the License is distributed on an "AS IS" BASIS,
    WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
    See the License for the specific language governing permissions and
    limitations under the License.
*/

#include <SpatialIndexOperatorHandler.hpp>

#include <cstdint>
#include <memory>
#include <mutex>
#include <vector>

/// Header-only WP2 implementation from wp2/cpp (include path set in nes-physical-operators/CMakeLists.txt).
#include <replayer.hpp>
#include <spatial_index.hpp>

#include <Util/Logger/Logger.hpp>
#include <ErrorHandling.hpp>

namespace NES
{

struct SpatialIndexOperatorHandler::Impl
{
    /// data/rectangles.csv (prototype: hard-coded, same order).
    std::vector<wp2::Rect> rects{
        {"R1_center", 13.375, 13.43, 52.485, 52.54},
        {"R2_alex", 13.4, 13.42, 52.517, 52.527},
        {"R3_ring", 13.28, 13.52, 52.45, 52.58},
        {"R4_west", 13.15, 13.25, 52.5, 52.56},
    };
    std::unique_ptr<wp2::SpatialIndex> index;
    wp2::Replayer replayer;
    std::vector<wp2::Match> matches;
    std::vector<wp2::Count> counts;

    explicit Impl(IndexKind kind)
        : index(
              kind == IndexKind::Grid ? std::unique_ptr<wp2::SpatialIndex>(std::make_unique<wp2::GridIndex>(GridCellSizeDeg))
                                      : std::unique_ptr<wp2::SpatialIndex>(std::make_unique<wp2::ScanIndex>()))
        , replayer(rects, *index)
    {
    }

    const wp2::Match& at(uint64_t i) const
    {
        PRECONDITION(i < matches.size(), "SpatialIndex match {} requested, only {} available", i, matches.size());
        return matches[i];
    }
};

SpatialIndexOperatorHandler::SpatialIndexOperatorHandler(IndexKind kind) : impl(std::make_unique<Impl>(kind))
{
}

/// Logs the index counters once, when the query's handler is destroyed: which index ran, how many rectangle
/// queries it answered, how many points' coordinates those queries checked, and how many grid cells they
/// visited (always 0 for the scan index). This shows whether a query went through the grid or a full scan.
SpatialIndexOperatorHandler::~SpatialIndexOperatorHandler()
{
    if (impl)
    {
        NES_INFO(
            "SpatialIndex stats: index={} queries={} examined={} cells_visited={}",
            impl->index->name(),
            impl->replayer.stats().queries,
            impl->index->examined,
            impl->index->cells_visited);
    }
}

uint64_t SpatialIndexOperatorHandler::process(
    uint64_t id,
    uint64_t ts,
    uint64_t updateTs,
    uint64_t batch,
    uint64_t state,
    double lon,
    double lat,
    bool hasDelay,
    int64_t delaySeconds)
{
    const std::lock_guard lock(mutex);
    impl->matches.clear();
    impl->counts.clear();
    const wp2::Row row{
        .id = id,
        .ts = ts,
        .update_ts = updateTs,
        .batch = batch,
        .state = state,
        .lon = lon,
        .lat = lat,
        .has_delay = hasDelay,
        .delay_s = hasDelay ? delaySeconds : 0};
    impl->replayer.process(row, impl->matches, impl->counts);
    return impl->matches.size();
}

uint64_t SpatialIndexOperatorHandler::matchBatch(uint64_t i)
{
    const std::lock_guard lock(mutex);
    return impl->at(i).batch;
}

uint64_t SpatialIndexOperatorHandler::matchTs(uint64_t i)
{
    const std::lock_guard lock(mutex);
    return impl->at(i).ts;
}

uint64_t SpatialIndexOperatorHandler::matchRect(uint64_t i)
{
    const std::lock_guard lock(mutex);
    return impl->at(i).rect;
}

uint64_t SpatialIndexOperatorHandler::matchId(uint64_t i)
{
    const std::lock_guard lock(mutex);
    return impl->at(i).id;
}

bool SpatialIndexOperatorHandler::matchLate(uint64_t i)
{
    const std::lock_guard lock(mutex);
    return impl->at(i).late;
}

}
