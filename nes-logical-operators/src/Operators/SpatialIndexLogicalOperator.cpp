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

#include <Operators/SpatialIndexLogicalOperator.hpp>

#include <array>
#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include <Operators/LogicalOperatorFwd.hpp>
#include <Schema/Binder.hpp>
#include <Schema/Field.hpp>
#include <Schema/Schema.hpp>
#include <Schema/SchemaFwd.hpp>
#include <DataTypes/DataType.hpp>
#include <DataTypes/UnboundField.hpp>
#include <Identifiers/Identifier.hpp>
#include <fmt/format.h>
#include <magic_enum/magic_enum.hpp>

#include <Identifiers/Identifiers.hpp>
#include <Operators/LogicalOperator.hpp>
#include <Traits/Trait.hpp>
#include <Util/PlanRenderer.hpp>
#include <Util/Reflection.hpp>
#include <ErrorHandling.hpp>

namespace NES
{
namespace
{
std::string_view modeName(SpatialIndexLogicalOperator::Mode mode)
{
    switch (mode)
    {
        case SpatialIndexLogicalOperator::Mode::PassThrough:
            return "PASSTHROUGH";
        case SpatialIndexLogicalOperator::Mode::Grid:
            return "GRID";
        case SpatialIndexLogicalOperator::Mode::Scan:
            return "SCAN";
    }
    return "UNKNOWN";
}

/// Input fields the index modes read, with their required type (delay_s may be nullable).
constexpr std::array<std::pair<std::string_view, DataType::Type>, 8> RequiredInputFields{{
    {"id", DataType::Type::UINT64},
    {"ts", DataType::Type::UINT64},
    {"update_ts", DataType::Type::UINT64},
    {"batch", DataType::Type::UINT64},
    {"state", DataType::Type::UINT64},
    {"lon", DataType::Type::FLOAT64},
    {"lat", DataType::Type::FLOAT64},
    {"delay_s", DataType::Type::INT64},
}};
}

SpatialIndexLogicalOperator::SpatialIndexLogicalOperator(WeakLogicalOperator self, Mode mode)
    : ManagedByOperator(std::move(self)), mode(mode)
{
}

SpatialIndexLogicalOperator::SpatialIndexLogicalOperator(WeakLogicalOperator self, LogicalOperator child, Mode mode)
    : ManagedByOperator(std::move(self)), child(std::move(child)), mode(mode)
{
    inferLocalSchema();
}

TypedLogicalOperator<SpatialIndexLogicalOperator> SpatialIndexLogicalOperator::create(Mode mode)
{
    return TypedLogicalOperator<SpatialIndexLogicalOperator>{mode};
}

TypedLogicalOperator<SpatialIndexLogicalOperator> SpatialIndexLogicalOperator::create(LogicalOperator child, Mode mode)
{
    return TypedLogicalOperator<SpatialIndexLogicalOperator>{std::move(child), mode};
}

std::string_view SpatialIndexLogicalOperator::getName() const noexcept
{
    return NAME;
}

bool SpatialIndexLogicalOperator::operator==(const SpatialIndexLogicalOperator& rhs) const
{
    return mode == rhs.mode && outputSchema == rhs.outputSchema && traitSet == rhs.traitSet;
};

std::string SpatialIndexLogicalOperator::explain(ExplainVerbosity verbosity, OperatorId opId) const
{
    if (verbosity == ExplainVerbosity::Debug)
    {
        return fmt::format("SPATIAL_INDEX(opId: {}, mode: {}, traitSet: {})", opId, modeName(mode), traitSet.explain(verbosity));
    }
    return fmt::format("SPATIAL_INDEX({})", modeName(mode));
}

void SpatialIndexLogicalOperator::inferLocalSchema()
{
    PRECONDITION(child.has_value(), "Child not set when calling schema inference");
    const auto inputSchema = child->getOutputSchema();
    if (mode == Mode::PassThrough)
    {
        /// Pass-through: the output schema is the input schema.
        outputSchema = unbind(inputSchema);
        return;
    }

    const auto findField = [&inputSchema](std::string_view name) -> std::optional<Field>
    {
        const auto wanted = Identifier::parse(std::string(name));
        for (const auto& field : inputSchema)
        {
            if (field.getLastName() == wanted)
            {
                return field;
            }
        }
        return std::nullopt;
    };
    for (const auto& [name, type] : RequiredInputFields)
    {
        const auto field = findField(name);
        if (!field.has_value() || !field->getDataType().isType(type))
        {
            throw CannotInferSchema(
                "SPATIAL INDEX {} requires an input field {} of type {}", modeName(mode), name, magic_enum::enum_name(type));
        }
    }

    /// Match record: batch, ts and id keep the input fields (and therefore their physical names); rect and late are new.
    const auto notNull = DataType::NULLABLE::NOT_NULLABLE;
    std::vector<UnqualifiedUnboundField> fields{
        findField("batch")->unbound(),
        findField("ts")->unbound(),
        UnqualifiedUnboundField{Identifier::parse("rect"), DataType{DataType::Type::UINT64, notNull}},
        findField("id")->unbound(),
        UnqualifiedUnboundField{Identifier::parse("late"), DataType{DataType::Type::BOOLEAN, notNull}}};
    auto schema = Schema<UnqualifiedUnboundField, Unordered>::tryCreateCollisionFree(fields);
    if (!schema.has_value())
    {
        throw CannotInferSchema("SPATIAL INDEX output schema has colliding field names");
    }
    outputSchema = std::move(schema).value();
}

SpatialIndexLogicalOperator SpatialIndexLogicalOperator::withInferredSchema() const
{
    PRECONDITION(child.has_value(), "Child not set when calling schema inference");
    auto copy = *this;
    copy.child = copy.child->withInferredSchema();
    copy.inferLocalSchema();
    return copy;
}

TraitSet SpatialIndexLogicalOperator::getTraitSet() const
{
    return traitSet;
}

SpatialIndexLogicalOperator SpatialIndexLogicalOperator::withTraitSet(TraitSet traitSet) const
{
    auto copy = *this;
    copy.traitSet = std::move(traitSet);
    return copy;
}

SpatialIndexLogicalOperator SpatialIndexLogicalOperator::withChildrenUnsafe(std::vector<LogicalOperator> children) const
{
    PRECONDITION(children.size() == 1, "Can only set exactly one child for spatial-index, got {}", children.size());
    auto copy = *this;
    copy.child = std::move(children.at(0));
    return copy;
}

SpatialIndexLogicalOperator SpatialIndexLogicalOperator::withChildren(std::vector<LogicalOperator> children) const
{
    PRECONDITION(children.size() == 1, "Can only set exactly one child for spatial-index, got {}", children.size());
    auto copy = *this;
    copy.child = std::move(children.at(0));
    copy.inferLocalSchema();
    return copy;
}

Schema<Field, Unordered> SpatialIndexLogicalOperator::getOutputSchema() const
{
    INVARIANT(outputSchema.has_value(), "Accessed output schema before calling schema inference");
    return NES::bindToOperator(self.lock(), outputSchema.value());
}

std::vector<LogicalOperator> SpatialIndexLogicalOperator::getChildren() const
{
    if (child.has_value())
    {
        return {*child};
    }
    return {};
}

LogicalOperator SpatialIndexLogicalOperator::getChild() const
{
    PRECONDITION(child.has_value(), "Child not set when trying to retrieve child");
    return child.value();
}

Reflected Reflector<TypedLogicalOperator<SpatialIndexLogicalOperator>>::operator()(
    const TypedLogicalOperator<SpatialIndexLogicalOperator>& op, const ReflectionContext& context) const
{
    return context.reflect(detail::ReflectedSpatialIndexLogicalOperator{.operatorId = op.getId(), .mode = op->getMode()});
}

Unreflector<TypedLogicalOperator<SpatialIndexLogicalOperator>>::Unreflector(ContextType operatorMapping) : plan(std::move(operatorMapping))
{
}

TypedLogicalOperator<SpatialIndexLogicalOperator>
Unreflector<TypedLogicalOperator<SpatialIndexLogicalOperator>>::operator()(const Reflected& rfl, const ReflectionContext& context) const
{
    auto [id, mode] = context.unreflect<detail::ReflectedSpatialIndexLogicalOperator>(rfl);
    auto children = plan->getChildrenFor(id, context);
    if (children.size() != 1)
    {
        throw CannotDeserialize("SpatialIndexLogicalOperator requires exactly one child, but got {}", children.size());
    }
    return SpatialIndexLogicalOperator::create(children.at(0), mode);
}
}

uint64_t std::hash<NES::SpatialIndexLogicalOperator>::operator()(const NES::SpatialIndexLogicalOperator& op) const noexcept
{
    return std::hash<std::string_view>{}("SpatialIndex") ^ static_cast<uint64_t>(op.mode);
}
