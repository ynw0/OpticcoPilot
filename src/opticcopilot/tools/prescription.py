"""Tools for applying explicit AI/user optical prescriptions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opticcopilot.tools.error_handler import requires_zemax
from opticcopilot.tools.schemas import (
    ApplyFirstOrderPrescriptionInput,
    ApplyFirstOrderPrescriptionOutput,
    ToolError,
    ToolResult,
)
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.utils import _unwrap_system


@requires_zemax("apply_first_order_prescription")
def apply_first_order_prescription(**kwargs: Any) -> ToolResult:
    """Apply explicit AI/user prescription rows to a real Zemax system."""

    inp = ApplyFirstOrderPrescriptionInput(**kwargs)
    if not inp.surfaces:
        return ToolResult.fail(
            ToolError(
                tool_name="apply_first_order_prescription",
                message="Explicit surfaces are required; no local prescription will be inferred.",
            )
        )

    system, error = _load_system(inp.system_id)
    if error is not None:
        return error

    try:
        if inp.title:
            from opticcopilot.zemax.system import set_system_title

            set_system_title(system, inp.title)
        if inp.material_catalogs:
            from opticcopilot.zemax.system import set_material_catalog

            for catalog in inp.material_catalogs:
                set_material_catalog(system, str(catalog))
        if inp.wavelengths is not None:
            from opticcopilot.zemax.wavelengths import set_wavelengths

            set_wavelengths(system, [float(item) for item in inp.wavelengths])
        if inp.fields is not None:
            from opticcopilot.zemax.fields import set_fields

            if not inp.field_type:
                raise ZemaxSystemError("field_type is required when fields are provided")
            set_fields(system, inp.field_type, inp.fields)
        if inp.aperture is not None:
            _apply_explicit_aperture(system, inp.aperture)

        applied = _apply_surface_rows(
            system,
            inp.surfaces,
            insert_missing_surfaces=inp.insert_missing_surfaces,
        )
        sys = _unwrap_system(system)
        return ToolResult.ok(
            ApplyFirstOrderPrescriptionOutput(
                system_id=str(id(system)),
                applied_surfaces=applied,
                surface_count=int(sys.LDE.NumberOfSurfaces),
                success=True,
            ).model_dump()
        )
    except (ZemaxSystemError, TypeError, ValueError, RuntimeError, AttributeError) as exc:
        return ToolResult.fail(
            ToolError(
                tool_name="apply_first_order_prescription",
                message=str(exc),
                details={"system_id": inp.system_id},
            )
        )


def _load_system(system_id: str) -> tuple[Any | None, ToolResult | None]:
    from opticcopilot.zemax.connection import ZemaxConnection

    conn = ZemaxConnection()
    path = Path(system_id)
    if path.suffix.lower() in {".zmx", ".zos"} or "\\" in system_id or "/" in system_id:
        if not path.exists():
            return None, ToolResult.fail(
                ToolError(
                    tool_name="apply_first_order_prescription",
                    message=f"Lens file does not exist: {system_id}",
                )
            )
        return conn.open_system(str(path.resolve())), None
    system = conn.primary_system
    if system is None:
        return None, ToolResult.fail(
            ToolError(
                tool_name="apply_first_order_prescription",
                message="No active Zemax optical system is loaded.",
            )
        )
    return system, None


def _apply_explicit_aperture(system: Any, aperture: dict[str, Any]) -> None:
    from opticcopilot.zemax.enums import ApertureType
    from opticcopilot.zemax.system import set_aperture

    raw_type = str(aperture.get("type") or "").strip()
    if not raw_type:
        raise ZemaxSystemError("aperture.type is required")
    if "value" not in aperture:
        raise ZemaxSystemError("aperture.value is required")
    try:
        aperture_type = ApertureType(raw_type)
    except ValueError as exc:
        raise ZemaxSystemError(f"Unsupported aperture.type: {raw_type}") from exc
    set_aperture(system, aperture_type, float(aperture["value"]))


def _apply_surface_rows(
    system: Any,
    rows: list[dict[str, Any]],
    *,
    insert_missing_surfaces: bool,
) -> list[dict[str, Any]]:
    sys = _unwrap_system(system)
    lde = sys.LDE
    normalized = [_normalize_surface_row(row) for row in rows]
    if insert_missing_surfaces:
        max_position = max(int(row["surface"]) for row in normalized)
        _ensure_surface_position(lde, max_position)

    applied: list[dict[str, Any]] = []
    for row in normalized:
        position = int(row["surface"])
        if position < 0 or position >= int(lde.NumberOfSurfaces):
            raise ZemaxSystemError(
                f"Surface {position} is outside current LDE row range; "
                "set insert_missing_surfaces=true or provide existing rows."
            )
        surface = lde.GetSurfaceAt(position)
        row_applied: dict[str, Any] = {"surface": position}
        for key, attr in (
            ("radius", "Radius"),
            ("thickness", "Thickness"),
            ("semi_diameter", "SemiDiameter"),
            ("conic", "Conic"),
        ):
            if key in row:
                value = float(row[key])
                setattr(surface, attr, value)
                row_applied[key] = value
        material = row.get("material", row.get("glass"))
        if material is not None:
            catalog = row.get("catalog")
            surface.Material = f"{catalog}::{material}" if catalog else str(material)
            row_applied["material"] = str(surface.Material)
        if "comment" in row:
            surface.Comment = str(row["comment"])
            row_applied["comment"] = str(row["comment"])
        if "is_stop" in row:
            surface.IsStop = bool(row["is_stop"])
            row_applied["is_stop"] = bool(row["is_stop"])
        applied.append(row_applied)
    if hasattr(sys, "UpdateStatus"):
        sys.UpdateStatus()
    return applied


def _normalize_surface_row(row: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise ZemaxSystemError("Each surface prescription row must be an object")
    surface_raw = row.get("surface", row.get("position", row.get("index")))
    if surface_raw is None:
        raise ZemaxSystemError("Each surface row must include surface")
    try:
        surface = int(surface_raw)
    except (TypeError, ValueError) as exc:
        raise ZemaxSystemError("Surface row index must be an integer") from exc
    normalized = dict(row)
    normalized["surface"] = surface
    return normalized


def _ensure_surface_position(lde: Any, max_position: int) -> None:
    if max_position < 0:
        raise ZemaxSystemError("Surface row index must be non-negative")
    while int(lde.NumberOfSurfaces) - 1 <= max_position:
        insert_at = max(int(lde.NumberOfSurfaces) - 1, 1)
        lde.InsertNewSurfaceAt(insert_at)
