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

#pragma once

#include <cstdint>
#include <memory>
#include <mutex>
#include <Runtime/Execution/OperatorHandler.hpp>

namespace NES
{

/// State of the WP2 SpatialIndex operator (prototype). It wraps the verified standalone implementation in
/// wp2/cpp (wp2::Replayer with wp2::GridIndex or wp2::ScanIndex), unchanged, behind a scalar interface that
/// generated code can call through nautilus::invoke:
///   process(row)  feeds one record (accepted by LatestByKey) and returns the number of matches it produced
///                 (non-zero only for boundary rows, id = 0); matchX(i) then returns field X of match i.
/// The matches of a boundary stay valid until the next process() call, so the operator assumes one worker
/// and an ordered source (same assumption as LatestByKey). Rectangles are the four rows of data/rectangles.csv,
/// hard-coded; the rect output is the 0-based row position (0 = R1_center, 1 = R2_alex, 2 = R3_ring, 3 = R4_west).
class SpatialIndexOperatorHandler final : public OperatorHandler
{
public:
    enum class IndexKind : uint8_t
    {
        Grid,
        Scan
    };

    static constexpr double GridCellSizeDeg = 0.05;

    explicit SpatialIndexOperatorHandler(IndexKind kind);
    ~SpatialIndexOperatorHandler() override;

    void start(PipelineExecutionContext&) override { }
    void stop(QueryTerminationType, PipelineExecutionContext&) override { }

    uint64_t process(
        uint64_t id,
        uint64_t ts,
        uint64_t updateTs,
        uint64_t batch,
        uint64_t state,
        double lon,
        double lat,
        bool hasDelay,
        int64_t delaySeconds);

    uint64_t matchBatch(uint64_t i);
    uint64_t matchTs(uint64_t i);
    uint64_t matchRect(uint64_t i);
    uint64_t matchId(uint64_t i);
    bool matchLate(uint64_t i);

private:
    struct Impl;
    std::mutex mutex;
    std::unique_ptr<Impl> impl;
};

}
