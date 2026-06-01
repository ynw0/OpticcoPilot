"""Pydantic models for optical domain types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class LensSurface(BaseModel):
    """Represents a single surface in an optical system.

    Attributes:
        curvature_radius: Radius of curvature in mm (Decimal for precision).
        thickness: Distance to next surface in mm.
        material: Glass name (e.g., "N-BK7", "FusedSilica").
        semi_diameter: Half aperture diameter in mm.
        conic: Conic coefficient (0 = sphere, negative = hyperboloid).
        asphere_terms: Higher-order asphere coefficients [A2, A4, A6, ...].
        comment: Optional annotation for the surface.
    """

    curvature_radius: Decimal
    thickness: Decimal
    material: str
    semi_diameter: Decimal
    conic: Decimal = Field(default=Decimal("0"))
    asphere_terms: list[Decimal] = Field(default_factory=list)
    comment: str = Field(default="")


class OpticalSystem(BaseModel):
    """Complete optical system specification.

    Attributes:
        name: System identifier.
        surfaces: Ordered list of lens surfaces (object to image).
        wavelengths: Design wavelengths in microns.
        fields: Field points as (x, y, weight) tuples in mm.
        aperture: Aperture specification dict with type and value.
    """

    name: str
    surfaces: list[LensSurface]
    wavelengths: list[float]
    fields: list[tuple]
    aperture: dict


class AnalysisResult(ABC, BaseModel):
    """Abstract base for Zemax analysis results.

    Attributes:
        analysis_type: Type identifier (e.g., "MTF", "SpotDiagram").
        data: Raw analysis data dictionary.
        timestamp: When the analysis was run.
        system_name: Name of the optical system analyzed.
    """

    analysis_type: str
    data: dict
    timestamp: datetime
    system_name: str

    @abstractmethod
    def summary(self) -> str:
        """Generate a human-readable summary of the analysis result."""
        ...


class MTFResult(AnalysisResult):
    """Modulation Transfer Function analysis results.

    Attributes:
        frequencies: Spatial frequencies in cycles/mm.
        mtf_values: MTF data keyed by field and character (e.g., "tangential", "sagittal").
        field_data: Per-field MTF summary.
    """

    frequencies: list[float]
    mtf_values: dict
    field_data: dict

    def summary(self) -> str:
        """Return a summary of MTF results."""
        fields = list(self.field_data.keys())
        return f"MTF Analysis: {len(fields)} fields, {len(self.frequencies)} frequencies"


class SpotDiagramResult(AnalysisResult):
    """Spot diagram analysis results.

    Attributes:
        coordinates: Ray intersection coordinates per field.
        rms_radius: RMS spot radius per field.
        geo_radius: Geometric radius per field.
        field_positions: List of field point positions.
    """

    coordinates: dict
    rms_radius: dict
    geo_radius: dict
    field_positions: list[Any]

    def summary(self) -> str:
        """Return a summary of spot diagram results."""
        fields = list(self.rms_radius.keys())
        return f"Spot Diagram: {len(fields)} fields, avg RMS radius {sum(self.rms_radius.values()) / len(fields) if fields else 0:.3f}"


class RayFanResult(AnalysisResult):
    """Ray fan analysis results.

    Attributes:
        field_points: List of field point positions.
        ray_data: Ray error data per field.
        pupil_coords: Pupil coordinates for each ray.
    """

    field_points: list[Any]
    ray_data: dict
    pupil_coords: list[Any]

    def summary(self) -> str:
        """Return a summary of ray fan results."""
        return f"Ray Fan: {len(self.field_points)} field points"


class FieldCurvatureResult(AnalysisResult):
    """Field curvature analysis results.

    Attributes:
        field_positions: List of field point positions.
        tangential_curvature: Tangential curvature data per field.
        sagittal_curvature: Sagittal curvature data per field.
    """

    field_positions: list[Any]
    tangential_curvature: dict
    sagittal_curvature: dict

    def summary(self) -> str:
        """Return a summary of field curvature results."""
        return f"Field Curvature: {len(self.field_positions)} fields"


class DistortionResult(AnalysisResult):
    """Distortion analysis results.

    Attributes:
        field_positions: List of field point positions.
        distortion_values: Distortion percentage per field.
        max_distortion: Maximum distortion observed.
    """

    field_positions: list[Any]
    distortion_values: dict
    max_distortion: float

    def summary(self) -> str:
        """Return a summary of distortion results."""
        return f"Distortion: max {self.max_distortion:.2f}%, {len(self.field_positions)} fields"


class GenericAnalysisResult(AnalysisResult):
    """Generic analysis result for types without dedicated sub-classes.

    Used by _parse_analysis_result when the analysis type does not map
    to a specific result subclass.
    """

    def summary(self) -> str:
        """Return a generic summary."""
        return f"{self.analysis_type} analysis"


class MeritFunctionConfig(BaseModel):
    """Merit function configuration for optimization.

    Attributes:
        operands: List of operand specifications (type, target, weight, etc.).
        targets: Target values keyed by operand index.
        weights: Weight values keyed by operand index.
    """

    operands: list[dict]
    targets: dict
    weights: dict


class OptimizationResult(BaseModel):
    """Result of an optimization run.

    Attributes:
        initial_merit: Merit function value before optimization.
        final_merit: Merit function value after optimization.
        iterations: Number of iterations performed.
        improved: Whether the merit function was reduced.
    """

    initial_merit: float
    final_merit: float
    iterations: int
    improved: bool
    timeout_seconds: int | None = None
    tool_run_count: int = 1


class KnowledgeEntry(BaseModel):
    """Represents a single knowledge entry for RAG retrieval.

    Attributes:
        id: Unique identifier for the entry.
        content: Text content of the knowledge entry.
        metadata: Arbitrary metadata dictionary.
        embedding: Optional vector embedding for semantic search.
        source: Origin source of the knowledge (e.g., file path, URL).
        category: Category label for organizing entries.
    """

    id: str
    content: str
    metadata: dict = Field(default_factory=dict)
    embedding: list[float] | None = None
    source: str
    category: str


class KnowledgeQueryResult(BaseModel):
    """Result of a knowledge base query.

    Attributes:
        query: The search query string.
        results: List of matching KnowledgeEntry instances.
        total_count: Total number of matches found.
        search_time_ms: Time taken to perform search in milliseconds.
    """

    query: str
    results: list[KnowledgeEntry]
    total_count: int
    search_time_ms: float
