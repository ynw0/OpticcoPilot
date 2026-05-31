"""Tool registry for OpticCopilot."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from opticcopilot.tools.schemas import ToolResult


class ToolNotFoundError(Exception):
    """Raised when a tool is not found in the registry."""

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Tool not found: {name}")


class ToolValidationError(Exception):
    """Raised when tool input/output validation fails."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class ToolRegistry:
    """Registry for tool name→function lookup with schema validation."""

    def __init__(self) -> None:
        self._tools: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def register(
        self,
        name: str,
        func: Callable[..., ToolResult],
        schema_in: type[BaseModel],
        schema_out: type[BaseModel],
    ) -> None:
        """Register a tool with its function and schemas."""
        with self._lock:
            self._tools[name] = {
                "name": name,
                "func": func,
                "schema_in": schema_in,
                "schema_out": schema_out,
            }

    def get_tool(self, name: str) -> dict[str, Any]:
        """Get tool metadata by name."""
        with self._lock:
            if name not in self._tools:
                raise ToolNotFoundError(name)
            return dict(self._tools[name])

    def list_tools(self) -> list[str]:
        """Return all registered tool names."""
        with self._lock:
            return sorted(self._tools.keys())

    def call(self, tool_name: str, **kwargs: Any) -> ToolResult:
        """Call a tool by name with validated input/output."""
        tool = self.get_tool(tool_name)
        schema_in = tool["schema_in"]
        schema_out = tool["schema_out"]
        func = tool["func"]

        try:
            validated_input = schema_in(**kwargs)
        except Exception as e:
            raise ToolValidationError(
                f"Input validation failed for {tool_name}: {e}"
            ) from e

        result = func(**validated_input.model_dump())

        if not isinstance(result, ToolResult):
            raise ToolValidationError(f"Tool {tool_name} did not return ToolResult")

        if result.success and result.data is not None:
            try:
                schema_out(**result.data)
            except Exception as e:
                raise ToolValidationError(
                    f"Output validation failed for {tool_name}: {e}"
                ) from e

        return result


def register_all(registry: ToolRegistry) -> None:
    """Register all 23 tools in the registry."""
    from opticcopilot.tools import (
        knowledge,
        lens_ops,
        optic_tools,
        reporting,
        scanning,
        versioning,
        zosapi,
    )
    from opticcopilot.tools.schemas import (
        AnalyzeLensInput,
        AnalyzeLensOutput,
        BuildIntelligentMeritInput,
        BuildIntelligentMeritOutput,
        BuildMeritFunctionInput,
        BuildMeritFunctionOutput,
        CompareVersionsInput,
        CompareVersionsOutput,
        CreateLensSystemInput,
        CreateLensSystemOutput,
        GenerateReportInput,
        GenerateReportOutput,
        ListSnapshotsInput,
        ListSnapshotsOutput,
        OpenLensFileInput,
        OpenLensFileOutput,
        OptimizeLensInput,
        OptimizeLensOutput,
        RecommendLensFormInput,
        RecommendLensFormOutput,
        RestoreSnapshotInput,
        RestoreSnapshotOutput,
        SaveLensFileInput,
        SaveLensFileOutput,
        SaveSnapshotInput,
        SaveSnapshotOutput,
        ScanAsphereInput,
        ScanAsphereOutput,
        ScanGlassInput,
        ScanGlassOutput,
        ScanParameterInput,
        ScanParameterOutput,
        ScanRadiusInput,
        ScanRadiusOutput,
        ScanStopInput,
        ScanStopOutput,
        ScanThicknessInput,
        ScanThicknessOutput,
        SearchOpticalKnowledgeInput,
        SearchOpticalKnowledgeOutput,
        SearchLensCasesInput,
        SearchLensCasesOutput,
        ExplainDecisionInput,
        ExplainDecisionOutput,
        TuneWeightsInput,
        TuneWeightsOutput,
        ZOSAPICallInput,
        ZOSAPICallOutput,
        ZOSAPIGetInput,
        ZOSAPIGetOutput,
        ZOSAPIInventoryInput,
        ZOSAPIInventoryOutput,
        ZOSAPISetInput,
        ZOSAPISetOutput,
        ZOSAPITypeInput,
        ZOSAPITypeOutput,
    )

    registry.register(
        "create_lens_system",
        lens_ops.create_lens_system,
        CreateLensSystemInput,
        CreateLensSystemOutput,
    )
    registry.register(
        "open_lens_file",
        lens_ops.open_lens_file,
        OpenLensFileInput,
        OpenLensFileOutput,
    )
    registry.register(
        "save_lens_file",
        lens_ops.save_lens_file,
        SaveLensFileInput,
        SaveLensFileOutput,
    )
    registry.register(
        "analyze_lens",
        lens_ops.analyze_lens,
        AnalyzeLensInput,
        AnalyzeLensOutput,
    )
    registry.register(
        "optimize_lens",
        lens_ops.optimize_lens,
        OptimizeLensInput,
        OptimizeLensOutput,
    )
    registry.register(
        "build_merit_function",
        optic_tools.build_merit_function,
        BuildMeritFunctionInput,
        BuildMeritFunctionOutput,
    )
    registry.register(
        "scan_parameter",
        scanning.scan_parameter,
        ScanParameterInput,
        ScanParameterOutput,
    )
    registry.register(
        "compare_versions",
        versioning.compare_versions,
        CompareVersionsInput,
        CompareVersionsOutput,
    )
    registry.register(
        "generate_report",
        reporting.generate_report,
        GenerateReportInput,
        GenerateReportOutput,
    )
    registry.register(
        "search_optical_knowledge",
        knowledge.search_optical_knowledge,
        SearchOpticalKnowledgeInput,
        SearchOpticalKnowledgeOutput,
    )
    registry.register(
        "recommend_lens_form",
        knowledge.recommend_lens_form,
        RecommendLensFormInput,
        RecommendLensFormOutput,
    )
    registry.register(
        "scan_radius",
        scanning.scan_radius,
        ScanRadiusInput,
        ScanRadiusOutput,
    )
    registry.register(
        "scan_thickness",
        scanning.scan_thickness,
        ScanThicknessInput,
        ScanThicknessOutput,
    )
    registry.register(
        "scan_glass",
        scanning.scan_glass,
        ScanGlassInput,
        ScanGlassOutput,
    )
    registry.register(
        "scan_stop",
        scanning.scan_stop,
        ScanStopInput,
        ScanStopOutput,
    )
    registry.register(
        "scan_asphere",
        scanning.scan_asphere,
        ScanAsphereInput,
        ScanAsphereOutput,
    )
    registry.register(
        "save_snapshot",
        versioning.save_snapshot,
        SaveSnapshotInput,
        SaveSnapshotOutput,
    )
    registry.register(
        "list_snapshots",
        versioning.list_snapshots,
        ListSnapshotsInput,
        ListSnapshotsOutput,
    )
    registry.register(
        "restore_snapshot",
        versioning.restore_snapshot,
        RestoreSnapshotInput,
        RestoreSnapshotOutput,
    )
    registry.register(
        "build_intelligent_merit",
        knowledge.build_intelligent_merit_tool,
        BuildIntelligentMeritInput,
        BuildIntelligentMeritOutput,
    )
    registry.register(
        "tune_weights",
        knowledge.tune_weights_tool,
        TuneWeightsInput,
        TuneWeightsOutput,
    )
    registry.register(
        "search_lens_cases",
        knowledge.search_lens_cases,
        SearchLensCasesInput,
        SearchLensCasesOutput,
    )
    registry.register(
        "explain_decision",
        reporting.explain_decision_tool,
        ExplainDecisionInput,
        ExplainDecisionOutput,
    )
    registry.register(
        "zosapi_inventory",
        zosapi.zosapi_inventory,
        ZOSAPIInventoryInput,
        ZOSAPIInventoryOutput,
    )
    registry.register(
        "zosapi_type",
        zosapi.zosapi_type,
        ZOSAPITypeInput,
        ZOSAPITypeOutput,
    )
    registry.register(
        "zosapi_get",
        zosapi.zosapi_get,
        ZOSAPIGetInput,
        ZOSAPIGetOutput,
    )
    registry.register(
        "zosapi_set",
        zosapi.zosapi_set,
        ZOSAPISetInput,
        ZOSAPISetOutput,
    )
    registry.register(
        "zosapi_call",
        zosapi.zosapi_call,
        ZOSAPICallInput,
        ZOSAPICallOutput,
    )
