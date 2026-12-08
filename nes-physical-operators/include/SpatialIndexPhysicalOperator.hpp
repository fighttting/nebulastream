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
#include <optional>
#include <utility>
#include <Identifiers/QualifiedIdentifier.hpp>
#include <Runtime/Execution/OperatorHandler.hpp>
#include <PhysicalOperator.hpp>

namespace NES
{
/// WP2 spatial index after LatestByKey.
/// Without an index config: stateless pass-through, every record (including boundary rows, id = 0) is forwarded unchanged.
/// With an index config: every record is fed to the SpatialIndexOperatorHandler; non-boundary records are consumed and each
/// boundary record is replaced by one output record (batch, ts, rect, id, late) per match.
class SpatialIndexPhysicalOperator final : public PhysicalOperatorConcept
{
public:
    /// Physical field names (from the field-mapping traits) of the fields read and written in index mode.
    struct IndexConfig
    {
        OperatorHandlerId handlerId;
        QualifiedIdentifier inId, inTs, inUpdateTs, inBatch, inState, inLon, inLat, inDelay;
        QualifiedIdentifier outBatch, outTs, outRect, outId, outLate;
    };

    SpatialIndexPhysicalOperator() = default;
    explicit SpatialIndexPhysicalOperator(IndexConfig config) : config(std::move(config)) { }

    void execute(ExecutionContext& ctx, Record& record) const override;

    [[nodiscard]] std::optional<PhysicalOperator> getChild() const override { return child; }

    void setChild(PhysicalOperator next) override { child = std::move(next); }

private:
    std::optional<IndexConfig> config;
    std::optional<PhysicalOperator> child;
};
}
