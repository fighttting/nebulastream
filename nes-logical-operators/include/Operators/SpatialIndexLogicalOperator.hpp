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
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include <DataTypes/UnboundField.hpp>
#include <Identifiers/Identifiers.hpp>
#include <Operators/LogicalOperator.hpp>
#include <Operators/LogicalOperatorFwd.hpp>
#include <Schema/Schema.hpp>
#include <Schema/SchemaFwd.hpp>
#include <Serialization/ReflectedOperator.hpp>
#include <Traits/Trait.hpp>
#include <Traits/TraitSet.hpp>
#include <Util/PlanRenderer.hpp>
#include <Util/Reflection.hpp>

namespace NES
{

/// WP2 spatial index, placed directly after LatestByKey (SQL: `LATEST BY ... SPATIAL INDEX [GRID | SCAN]`).
/// PassThrough (no keyword): stateless, forwards every record unchanged, including boundary rows.
/// Grid / Scan (prototype): keeps the latest active position per vehicle in a spatial index and, at each boundary
/// row (id = 0), emits one record (batch, ts, rect, id, late) per vehicle of that batch inside one of the
/// hard-coded rectangles. Other input rows are consumed. Requires the input fields
/// id, ts, update_ts, batch, state (UINT64), lon, lat (FLOAT64) and delay_s (INT64, nullable).
class SpatialIndexLogicalOperator : public ManagedByOperator
{
public:
    enum class Mode : uint8_t
    {
        PassThrough,
        Grid,
        Scan
    };

    explicit SpatialIndexLogicalOperator(WeakLogicalOperator self, Mode mode = Mode::PassThrough);
    SpatialIndexLogicalOperator(WeakLogicalOperator self, LogicalOperator child, Mode mode);

    static TypedLogicalOperator<SpatialIndexLogicalOperator> create(Mode mode = Mode::PassThrough);
    static TypedLogicalOperator<SpatialIndexLogicalOperator> create(LogicalOperator child, Mode mode);

    [[nodiscard]] Mode getMode() const { return mode; }

    [[nodiscard]] bool operator==(const SpatialIndexLogicalOperator& rhs) const;

    [[nodiscard]] SpatialIndexLogicalOperator withTraitSet(TraitSet traitSet) const;
    [[nodiscard]] TraitSet getTraitSet() const;

    [[nodiscard]] SpatialIndexLogicalOperator withChildrenUnsafe(std::vector<LogicalOperator> children) const;
    [[nodiscard]] SpatialIndexLogicalOperator withChildren(std::vector<LogicalOperator> children) const;
    [[nodiscard]] std::vector<LogicalOperator> getChildren() const;
    [[nodiscard]] LogicalOperator getChild() const;
    [[nodiscard]] Schema<Field, Unordered> getOutputSchema() const;

    [[nodiscard]] std::string explain(ExplainVerbosity verbosity, OperatorId) const;
    [[nodiscard]] std::string_view getName() const noexcept;

    [[nodiscard]] SpatialIndexLogicalOperator withInferredSchema() const;

private:
    static constexpr std::string_view NAME = "SpatialIndex";
    std::optional<LogicalOperator> child;
    Mode mode = Mode::PassThrough;

    void inferLocalSchema();
    /// Set during schema inference
    std::optional<Schema<UnqualifiedUnboundField, Unordered>> outputSchema;

    TraitSet traitSet;
    friend struct std::hash<SpatialIndexLogicalOperator>;
};

namespace detail
{
struct ReflectedSpatialIndexLogicalOperator
{
    OperatorId operatorId{OperatorId::INVALID};
    SpatialIndexLogicalOperator::Mode mode = SpatialIndexLogicalOperator::Mode::PassThrough;
};
}

template <>
struct Reflector<TypedLogicalOperator<SpatialIndexLogicalOperator>>
{
    Reflected operator()(const TypedLogicalOperator<SpatialIndexLogicalOperator>& op, const ReflectionContext& context) const;
};

template <>
struct Unreflector<TypedLogicalOperator<SpatialIndexLogicalOperator>>
{
    using ContextType = std::shared_ptr<ReflectedPlan>;
    ContextType plan;
    explicit Unreflector(ContextType operatorMapping);
    TypedLogicalOperator<SpatialIndexLogicalOperator> operator()(const Reflected& rfl, const ReflectionContext& context) const;
};

static_assert(LogicalOperatorConcept<SpatialIndexLogicalOperator>);
}

template <>
struct std::hash<NES::SpatialIndexLogicalOperator>
{
    uint64_t operator()(const NES::SpatialIndexLogicalOperator& op) const noexcept;
};
