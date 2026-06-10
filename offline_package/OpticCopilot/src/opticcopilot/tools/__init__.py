"""Tool exports for OpticCopilot."""

from __future__ import annotations

from opticcopilot.tools.registry import ToolRegistry, register_all
from opticcopilot.tools.schemas import (
    AnalyzeLensInput,
    AnalyzeLensOutput,
    BuildMeritFunctionInput,
    BuildMeritFunctionOutput,
    CompareVersionsInput,
    CompareVersionsOutput,
    CreateLensSystemInput,
    CreateLensSystemOutput,
    GenerateReportInput,
    GenerateReportOutput,
    OpenLensFileInput,
    OpenLensFileOutput,
    OptimizeLensInput,
    OptimizeLensOutput,
    SaveLensFileInput,
    SaveLensFileOutput,
    SearchOpticalKnowledgeInput,
    SearchOpticalKnowledgeOutput,
    ToolError,
    ToolResult,
)

__all__ = [
    "ToolRegistry",
    "register_all",
    "ToolResult",
    "ToolError",
    "CreateLensSystemInput",
    "CreateLensSystemOutput",
    "OpenLensFileInput",
    "OpenLensFileOutput",
    "SaveLensFileInput",
    "SaveLensFileOutput",
    "AnalyzeLensInput",
    "AnalyzeLensOutput",
    "OptimizeLensInput",
    "OptimizeLensOutput",
    "BuildMeritFunctionInput",
    "BuildMeritFunctionOutput",
    "CompareVersionsInput",
    "CompareVersionsOutput",
    "GenerateReportInput",
    "GenerateReportOutput",
    "SearchOpticalKnowledgeInput",
    "SearchOpticalKnowledgeOutput",
]
