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

#include <LoweringRules/LowerToPhysical/LowerToPhysicalSpatialIndex.hpp>

#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include <Identifiers/Identifier.hpp>
#include <Identifiers/QualifiedIdentifier.hpp>
#include <LoweringRules/AbstractLoweringRule.hpp>
#include <Operators/LogicalOperator.hpp>
#include <Operators/SpatialIndexLogicalOperator.hpp>
#include <Schema/Field.hpp>
#include <Traits/FieldMappingTrait.hpp>
#include <Traits/MemoryLayoutTypeTrait.hpp>
#include <Traits/TraitSet.hpp>
#include <Util/SchemaFactory.hpp>
#include <ErrorHandling.hpp>
#include <LoweringRuleRegistry.hpp>
#include <PhysicalOperator.hpp>
#include <SpatialIndexOperatorHandler.hpp>
#include <SpatialIndexPhysicalOperator.hpp>

namespace NES
{

namespace
{
/// Physical name of the field called `name` in the output schema of `op`, according to op's FieldMappingTrait.
QualifiedIdentifier physicalName(const LogicalOperator& op, std::string_view name)
{
    const auto wanted = Identifier::parse(std::string(name));
    const auto mapping = op.getTraitSet().get<FieldMappingTrait>();
    for (const auto& field : op.getOutputSchema())
    {
        if (field.getLastName() == wanted)
        {
            auto physical = mapping->getMapping(field.unbound());
            INVARIANT(physical.has_value(), "SpatialIndex: no field mapping for {}", name);
            return physical.value();
        }
    }
    INVARIANT(false, "SpatialIndex: field {} not in schema", name);
    std::unreachable();
}
}

LoweringRuleResultSubgraph LowerToPhysicalSpatialIndex::apply(LogicalOperator logicalOperator)
{
    const auto spatialIndex = logicalOperator.getAs<SpatialIndexLogicalOperator>();
    const auto traitSet = logicalOperator.getTraitSet();

    const auto memoryLayoutTypeTrait = traitSet.get<MemoryLayoutTypeTrait>();
    const auto memoryLayoutType = memoryLayoutTypeTrait->memoryLayout;

    const auto outputSchema = createPhysicalOutputSchema(traitSet);
    const auto inputSchema = createPhysicalOutputSchema(spatialIndex->getChild()->getTraitSet());

    const auto mode = spatialIndex->getMode();
    std::shared_ptr<PhysicalOperatorWrapper> wrapper;
    if (mode == SpatialIndexLogicalOperator::Mode::PassThrough)
    {
        wrapper = std::make_shared<PhysicalOperatorWrapper>(
            SpatialIndexPhysicalOperator(),
            inputSchema,
            outputSchema,
            memoryLayoutType,
            memoryLayoutType,
            PhysicalOperatorWrapper::PipelineLocation::INTERMEDIATE);
    }
    else
    {
        const auto child = spatialIndex->getChild();
        const auto handlerId = getNextOperatorHandlerId();
        auto handler = std::make_shared<SpatialIndexOperatorHandler>(
            mode == SpatialIndexLogicalOperator::Mode::Grid ? SpatialIndexOperatorHandler::IndexKind::Grid
                                                            : SpatialIndexOperatorHandler::IndexKind::Scan);
        const SpatialIndexPhysicalOperator::IndexConfig config{
            .handlerId = handlerId,
            .inId = physicalName(child, "id"),
            .inTs = physicalName(child, "ts"),
            .inUpdateTs = physicalName(child, "update_ts"),
            .inBatch = physicalName(child, "batch"),
            .inState = physicalName(child, "state"),
            .inLon = physicalName(child, "lon"),
            .inLat = physicalName(child, "lat"),
            .inDelay = physicalName(child, "delay_s"),
            .outBatch = physicalName(logicalOperator, "batch"),
            .outTs = physicalName(logicalOperator, "ts"),
            .outRect = physicalName(logicalOperator, "rect"),
            .outId = physicalName(logicalOperator, "id"),
            .outLate = physicalName(logicalOperator, "late")};
        wrapper = std::make_shared<PhysicalOperatorWrapper>(
            SpatialIndexPhysicalOperator(config),
            inputSchema,
            outputSchema,
            memoryLayoutType,
            memoryLayoutType,
            handlerId,
            handler,
            PhysicalOperatorWrapper::PipelineLocation::INTERMEDIATE);
    }

    /// Creates a physical leaf for each logical leaf. Required, as this operator can have any number of sources.
    std::vector leaves(logicalOperator.getChildren().size(), wrapper);
    return {.root = wrapper, .leaves = {leaves}};
};
}
