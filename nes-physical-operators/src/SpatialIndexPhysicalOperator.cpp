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

#include <cstdint>
#include <DataTypes/VarVal.hpp>
#include <Interface/Record.hpp>
#include <ExecutionContext.hpp>
#include <SpatialIndexOperatorHandler.hpp>
#include <SpatialIndexPhysicalOperator.hpp>
#include <function.hpp>

namespace NES
{
namespace
{
uint64_t processRow(
    OperatorHandler* handler,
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
    return static_cast<SpatialIndexOperatorHandler*>(handler)->process(id, ts, updateTs, batch, state, lon, lat, hasDelay, delaySeconds);
}

uint64_t matchBatch(OperatorHandler* handler, uint64_t i)
{
    return static_cast<SpatialIndexOperatorHandler*>(handler)->matchBatch(i);
}

uint64_t matchTs(OperatorHandler* handler, uint64_t i)
{
    return static_cast<SpatialIndexOperatorHandler*>(handler)->matchTs(i);
}

uint64_t matchRect(OperatorHandler* handler, uint64_t i)
{
    return static_cast<SpatialIndexOperatorHandler*>(handler)->matchRect(i);
}

uint64_t matchId(OperatorHandler* handler, uint64_t i)
{
    return static_cast<SpatialIndexOperatorHandler*>(handler)->matchId(i);
}

bool matchLate(OperatorHandler* handler, uint64_t i)
{
    return static_cast<SpatialIndexOperatorHandler*>(handler)->matchLate(i);
}
}

void SpatialIndexPhysicalOperator::execute(ExecutionContext& ctx, Record& record) const
{
    if (!config.has_value())
    {
        executeChild(ctx, record);
        return;
    }
    const auto& c = config.value();
    const auto id = record.read(c.inId).getRawValueAs<nautilus::val<uint64_t>>();
    const auto ts = record.read(c.inTs).getRawValueAs<nautilus::val<uint64_t>>();
    const auto updateTs = record.read(c.inUpdateTs).getRawValueAs<nautilus::val<uint64_t>>();
    const auto batch = record.read(c.inBatch).getRawValueAs<nautilus::val<uint64_t>>();
    const auto state = record.read(c.inState).getRawValueAs<nautilus::val<uint64_t>>();
    const auto lon = record.read(c.inLon).getRawValueAs<nautilus::val<double>>();
    const auto lat = record.read(c.inLat).getRawValueAs<nautilus::val<double>>();
    const auto& delay = record.read(c.inDelay);
    const nautilus::val<bool> hasDelay = !delay.isNull();
    const auto delaySeconds = delay.getRawValueAs<nautilus::val<int64_t>>();

    const auto handler = ctx.getGlobalOperatorHandler(c.handlerId);
    const nautilus::val<uint64_t> matches
        = nautilus::invoke(processRow, handler, id, ts, updateTs, batch, state, lon, lat, hasDelay, delaySeconds);
    /// Boundary rows produce one output record per match, all other rows produce none.
    for (nautilus::val<uint64_t> i = 0; i < matches; i = i + 1)
    {
        Record match;
        match.write(c.outBatch, VarVal(nautilus::invoke(matchBatch, handler, i)));
        match.write(c.outTs, VarVal(nautilus::invoke(matchTs, handler, i)));
        match.write(c.outRect, VarVal(nautilus::invoke(matchRect, handler, i)));
        match.write(c.outId, VarVal(nautilus::invoke(matchId, handler, i)));
        match.write(c.outLate, VarVal(nautilus::invoke(matchLate, handler, i)));
        executeChild(ctx, match);
    }
}
}
