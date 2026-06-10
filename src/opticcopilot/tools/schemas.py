"""Tool I/O schemas for OpticCopilot."""

from __future__ import annotations

from typing import Any, Generic, TypeVar, Type

from pydantic import BaseModel, Field, model_validator

T = TypeVar("T")


# =============================================================================
# StructuredError
# =============================================================================

class StructuredError(BaseModel):
    """Structured error payload for tool failures.

    Attributes:
        code: Machine-readable error code (e.g. capability_not_supported).
        message: Human-readable error message.
        details: Optional additional context as key-value pairs.
    """

    code: str
    message: str
    details: dict | None = None


# Standard error codes
capability_not_supported = "capability_not_supported"
validation_error = "validation_error"
zemax_not_available = "zemax_not_available"
format_not_supported = "format_not_supported"


class ToolError(Exception):
    """Exception for tool execution errors."""

    def __init__(self, tool_name: str, message: str, details: dict | None = None) -> None:
        self.tool_name = tool_name
        self.message = message
        self.details = details or {}
        super().__init__(f"[{tool_name}] {message}")

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "code": "tool_error",
            "tool_name": self.tool_name,
            "message": self.message,
            "details": self.details,
        }


class ToolResult(BaseModel, Generic[T]):
    """Generic result type for tool execution.

    Attributes:
        success: Whether the tool executed successfully.
        data: The result data (only present if success=True).
        error: The error information (only present if success=False).
    """

    model_config = {"extra": "forbid", "arbitrary_types_allowed": True}

    success: bool
    data: T | None = None
    error: dict | None = None

    @model_validator(mode="after")
    def _validate_state(self) -> ToolResult:
        if self.success and self.data is None:
            raise ValueError("success=True requires data to be set")
        if not self.success and self.error is None:
            raise ValueError("success=False requires error to be set")
        if self.success and self.error is not None:
            raise ValueError("success=True should not have error set")
        if not self.success and self.data is not None:
            raise ValueError("success=False should not have data set")
        return self

    @classmethod
    def ok(cls, data: T) -> ToolResult[T]:
        """Create a successful result."""
        return cls(success=True, data=data, error=None)

    @classmethod
    def fail(cls, error: ToolError | StructuredError | str) -> ToolResult[Any]:
        """Create a failed result.

        Args:
            error: Either a ToolError exception, a StructuredError instance,
                   or a plain string message (wrapped as unknown_error).
        """
        if isinstance(error, str):
            error = StructuredError(code="unknown_error", message=error).model_dump()
        elif isinstance(error, ToolError):
            error = error.model_dump()
        elif isinstance(error, StructuredError):
            error = error.model_dump()
        return cls(
            success=False,
            data=None,
            error=error,
        )


# =============================================================================
# CreateLensSystem
# =============================================================================

class CreateLensSystemInput(BaseModel):
    """Input for creating a new lens system."""

    model_config = {"extra": "forbid"}

    name: str = Field(description="System name")
    focal_length: float = Field(description="Focal length in mm")
    f_number: float = Field(description="F-number")
    fov: float = Field(description="Field of view in degrees")
    wavelengths: list[float] = Field(description="Design wavelengths in microns")
    fields: list[tuple] = Field(description="Field points as (x, y, weight) tuples")
    field_type: str = Field(default="Angle", description="Zemax field type")
    aperture: dict = Field(
        description=(
            "Explicit AI/user-confirmed aperture specification with type and value; "
            "the tool layer does not infer aperture defaults."
        )
    )
    lens_form: str = Field(default="", description="Lens form used for aperture selection")
    conjugate: str = Field(default="", description="Conjugate mode: infinite or finite")
    object_na: float | None = Field(default=None, description="Object-space numerical aperture")
    object_cone_angle: float | None = Field(default=None, description="Object cone angle in degrees")
    working_f_number: float | None = Field(default=None, description="Paraxial working F-number")


class CreateLensSystemOutput(BaseModel):
    """Output from creating a lens system."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="Unique system identifier")
    prescription: dict = Field(description="Lens prescription data")
    success: bool = Field(description="Whether creation succeeded")


# =============================================================================
# ApplyFirstOrderPrescription
# =============================================================================

class ApplyFirstOrderPrescriptionInput(BaseModel):
    """Input for applying an explicit AI/user first-order prescription."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="Existing system id or lens path")
    surfaces: list[dict[str, Any]] = Field(
        description="Explicit LDE surface rows and values proposed by AI/user"
    )
    title: str | None = Field(default=None, description="Optional system title")
    wavelengths: list[float] | None = Field(default=None, description="Optional wavelengths in micrometers")
    fields: list[tuple] | None = Field(default=None, description="Optional fields as explicit tuples")
    field_type: str | None = Field(default=None, description="Optional Zemax field type")
    aperture: dict[str, Any] | None = Field(default=None, description="Optional explicit aperture spec")
    material_catalogs: list[str] | None = Field(default=None, description="Optional material catalogs to add")
    insert_missing_surfaces: bool = Field(
        default=False,
        description="When true, insert missing LDE rows before the image surface",
    )


class ApplyFirstOrderPrescriptionOutput(BaseModel):
    """Output from applying an explicit prescription."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="System identifier")
    applied_surfaces: list[dict[str, Any]] = Field(description="Applied LDE row updates")
    surface_count: int = Field(description="Resulting LDE surface count")
    success: bool = Field(description="Whether application succeeded")


# =============================================================================
# Generic ZOS-API Bridge
# =============================================================================

class ZOSAPIInventoryInput(BaseModel):
    """Input for reflecting installed ZOS-API types."""

    model_config = {"extra": "forbid"}

    namespace_prefix: str = Field(default="ZOSAPI")
    kind: str = Field(default="", description="interfaces, classes, enums, delegates, or blank")
    limit: int = Field(default=500, ge=1, le=5000)


class ZOSAPIInventoryOutput(BaseModel):
    """Output for reflected ZOS-API inventory."""

    model_config = {"extra": "allow"}

    source: str
    namespace_prefix: str
    kind: str
    limit: int
    counts: dict
    namespace_count: int
    namespaces: dict
    types: list[dict]


class ZOSAPITypeInput(BaseModel):
    """Input for describing one reflected ZOS-API type."""

    model_config = {"extra": "forbid"}

    type_name: str


class ZOSAPITypeOutput(BaseModel):
    """Output for one reflected ZOS-API type."""

    model_config = {"extra": "allow"}

    name: str
    namespace: str
    kind: str
    properties: list[dict]
    methods: list[dict]
    enum_values: list[str]


class ZOSAPIGetInput(BaseModel):
    """Input for reading a ZOS-API object/property path."""

    model_config = {"extra": "forbid"}

    path: list[Any]


class ZOSAPIGetOutput(BaseModel):
    """Output from reading a ZOS-API path."""

    model_config = {"extra": "allow"}

    path: list[Any]
    value: Any
    type: str


class ZOSAPISetInput(BaseModel):
    """Input for writing a ZOS-API property path."""

    model_config = {"extra": "forbid"}

    path: list[Any]
    value: Any


class ZOSAPISetOutput(BaseModel):
    """Output from writing a ZOS-API property path."""

    model_config = {"extra": "allow"}

    path: list[Any]
    set: bool
    value: Any
    type: str


class ZOSAPICallInput(BaseModel):
    """Input for calling a ZOS-API method on a resolved path."""

    model_config = {"extra": "forbid"}

    path: list[Any]
    method: str
    args: list[Any] = Field(default_factory=list)


class ZOSAPICallOutput(BaseModel):
    """Output from calling a ZOS-API method."""

    model_config = {"extra": "allow"}

    path: list[Any]
    method: str
    args: list[Any]
    result: Any
    type: str


# =============================================================================
# OpenLensFile
# =============================================================================

class OpenLensFileInput(BaseModel):
    """Input for opening an existing lens file."""

    model_config = {"extra": "forbid"}

    file_path: str = Field(description="Path to .zmx file")


class OpenLensFileOutput(BaseModel):
    """Output from opening a lens file."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="Unique system identifier")
    name: str = Field(description="System name")
    success: bool = Field(description="Whether open succeeded")


# =============================================================================
# SaveLensFile
# =============================================================================

class SaveLensFileInput(BaseModel):
    """Input for saving a lens file."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="System identifier")
    output_path: str = Field(description="Destination file path")


class SaveLensFileOutput(BaseModel):
    """Output from saving a lens file."""

    model_config = {"extra": "forbid"}

    path: str = Field(description="Saved file path")
    success: bool = Field(description="Whether save succeeded")


# =============================================================================
# AnalyzeLens
# =============================================================================

class AnalyzeLensInput(BaseModel):
    """Input for lens analysis."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="System identifier")
    analysis_types: list[str] = Field(
        default_factory=list,
        description=(
            "Analysis types: mtf, spot, ray_fan, field_curvature, "
            "distortion, wavefront, seidel, relative_illumination, cra, "
            "zernike, full_field_aberration, optical_path_fan, system_layout, "
            "encircled_energy, or full_supported for every currently "
            "implemented real ZOS-API analysis wrapper"
        )
    )


class AnalyzeLensOutput(BaseModel):
    """Output from lens analysis."""

    model_config = {"extra": "forbid"}

    results: dict = Field(description="Analysis results keyed by type")
    params: dict = Field(default_factory=dict, description="Real system and quality summary")
    analysis_errors: dict = Field(default_factory=dict, description="Per-analysis real ZOS-API failures")
    interpretation: dict = Field(default_factory=dict, description="Optical interpretation from real analysis data")
    success: bool = Field(description="Whether analysis succeeded")


# =============================================================================
# OptimizeLens
# =============================================================================

class OptimizeLensInput(BaseModel):
    """Input for lens optimization."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="System identifier")
    template_name: str = Field(default="", description="Merit function template name")
    cycles: str = Field(default="5", description="Number of optimization cycles")
    requirements: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured design requirements for intelligent native-Zemax merit construction",
    )
    lens_form: str = Field(default="", description="Selected lens form")
    variable_selection: dict[str, Any] = Field(
        default_factory=dict,
        description="AI/user-confirmed variable plan for Zemax optimization",
    )
    optimization_strategy: dict[str, Any] = Field(
        default_factory=dict,
        description="AI/user-confirmed optimization strategy including phase_order",
    )


class OptimizeLensOutput(BaseModel):
    """Output from lens optimization."""

    model_config = {"extra": "forbid"}

    before: float = Field(description="Initial merit function value")
    after: float = Field(description="Final merit function value")
    improved: bool = Field(description="Whether merit improved")
    success: bool = Field(description="Whether optimization succeeded")
    strategy: dict[str, Any] = Field(default_factory=dict, description="Executed AI/user strategy")
    phases: list[dict[str, Any]] = Field(default_factory=list, description="Real optimization phase results")
    variables: list[dict[str, Any]] = Field(default_factory=list, description="Applied AI/user variables")


# =============================================================================
# BuildMeritFunction
# =============================================================================

class BuildMeritFunctionInput(BaseModel):
    """Input for building a merit function."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="System identifier")
    template_name: str = Field(default="", description="Merit function template name")
    merit_config: dict[str, Any] = Field(
        default_factory=dict,
        description="Explicit AI/user-confirmed merit configuration",
    )
    constraints: dict = Field(default_factory=dict, description="Optimization constraints")

    @model_validator(mode="after")
    def _require_template_or_config(self) -> BuildMeritFunctionInput:
        if not self.template_name and not self.merit_config:
            raise ValueError("template_name or merit_config is required")
        return self


class BuildMeritFunctionOutput(BaseModel):
    """Output from building a merit function."""

    model_config = {"extra": "forbid"}

    operand_count: int = Field(description="Number of merit function operands")
    operands: list[dict[str, Any]] = Field(default_factory=list, description="Applied MFE operands")
    success: bool = Field(description="Whether build succeeded")


# =============================================================================
# CompareVersions
# =============================================================================

class CompareVersionsInput(BaseModel):
    """Input for comparing two system versions."""

    model_config = {"extra": "forbid"}

    version_a: str = Field(description="First version identifier")
    version_b: str = Field(description="Second version identifier")


class CompareVersionsOutput(BaseModel):
    """Output from version comparison."""

    model_config = {"extra": "forbid"}

    differences: dict = Field(description="Differences between versions")
    success: bool = Field(description="Whether comparison succeeded")


# =============================================================================
# GenerateReport
# =============================================================================

class GenerateReportInput(BaseModel):
    """Input for generating a report."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="System identifier")
    output_path: str | None = Field(default=None, description="Optional output file path")
    analyses: dict | None = Field(default=None, description="Analysis results data")
    system_data: dict | None = Field(default=None, description="System parameter data (efl, f_number, ttl, etc.)")


class GenerateReportOutput(BaseModel):
    """Output from report generation."""

    model_config = {"extra": "forbid"}

    report_text: str = Field(description="Generated report Markdown text")
    path: str | None = Field(description="Saved file path if provided")
    success: bool = Field(description="Whether generation succeeded")


# =============================================================================
# SearchOpticalKnowledge
# =============================================================================

class SearchOpticalKnowledgeInput(BaseModel):
    """Input for searching optical knowledge."""

    model_config = {"extra": "forbid"}

    query: str = Field(description="Search query")
    n_results: int = Field(default=5, ge=1, description="Number of results to return")
    category: str | None = Field(default=None, description="Optional category filter")


class SearchOpticalKnowledgeOutput(BaseModel):
    """Output from knowledge search."""

    model_config = {"extra": "forbid"}

    results: list[dict] = Field(description="Search results")
    count: int = Field(description="Total result count")
    time_ms: float = Field(description="Search time in milliseconds")
    success: bool = Field(description="Whether search succeeded")


# =============================================================================
# SaveSnapshot
# =============================================================================

class SaveSnapshotInput(BaseModel):
    """Input for saving a snapshot."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="Unique system identifier")
    source_path: str = Field(description="Path to the source ZEMX file")
    metadata: dict | None = Field(default=None, description="Optional additional metadata")


class SaveSnapshotOutput(BaseModel):
    """Output from saving a snapshot."""

    model_config = {"extra": "forbid"}

    path: str = Field(description="Path to the saved snapshot")
    success: bool = Field(description="Whether save succeeded")


# =============================================================================
# ListSnapshots
# =============================================================================

class ListSnapshotsInput(BaseModel):
    """Input for listing snapshots."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="Unique system identifier")


class ListSnapshotsOutput(BaseModel):
    """Output from listing snapshots."""

    model_config = {"extra": "forbid"}

    snapshots: list[tuple] = Field(description="List of (timestamp, path) tuples")
    success: bool = Field(description="Whether listing succeeded")


# =============================================================================
# RestoreSnapshot
# =============================================================================

class RestoreSnapshotInput(BaseModel):
    """Input for restoring a snapshot."""

    model_config = {"extra": "forbid"}

    system_id: str = Field(description="Unique system identifier")
    timestamp: str = Field(description="Timestamp of the snapshot to restore")
    destination_path: str | None = Field(default=None, description="Optional destination path")


class RestoreSnapshotOutput(BaseModel):
    """Output from restoring a snapshot."""

    model_config = {"extra": "forbid"}

    path: str = Field(description="Path to the restored file")
    success: bool = Field(description="Whether restore succeeded")


# =============================================================================
# SearchLensCases
# =============================================================================

class SearchLensCasesInput(BaseModel):
    """Input for searching lens cases."""

    model_config = {"extra": "forbid"}

    specs: dict = Field(default_factory=dict, description="Optical specs (focal_length, f_number, fov)")


class SearchLensCasesOutput(BaseModel):
    """Output from lens cases search."""

    model_config = {"extra": "forbid"}

    cases: list[dict]
    count: int
    success: bool = True


# =============================================================================
# Empty schemas for tools that take no arguments or return no data
# =============================================================================

class EmptySchema(BaseModel):
    """Empty input schema for tools that take no arguments."""

    model_config = {"extra": "forbid"}


class EmptyOutputSchema(BaseModel):
    """Empty output schema for tools that return no data."""

    output: Any = Field(default=None)
    model_config = {"extra": "forbid"}


ToolSchemaType = Type[BaseModel]
