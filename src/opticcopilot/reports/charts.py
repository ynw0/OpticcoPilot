"""Chart generators for optical analysis reports.

All charts use matplotlib Agg backend, return base64-encoded PNG strings.
"""

from __future__ import annotations

import base64
from io import BytesIO
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.patches
from matplotlib.figure import Figure


def generate_mtf_chart(mtf_data: dict[str, Any] | None) -> str:
    """Generate MTF curve chart as base64 PNG.

    Args:
        mtf_data: Dict with 'frequencies' (list[float]) and 'mtf_values' (dict of
            field_name -> list[float]). Each field has tangential + sagittal series.

    Returns:
        Base64-encoded PNG data URI string starting with 'data:image/png;base64,'.
        Returns placeholder image if data is None or empty.
    """
    if mtf_data is None:
        return _placeholder_image("MTF Data not available")

    frequencies = mtf_data.get("frequencies", [])
    mtf_values = mtf_data.get("mtf_values", {})

    if not frequencies or not mtf_values:
        return _placeholder_image("MTF Data not available")

    fig = Figure(figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)

    for field_name, values in mtf_values.items():
        if isinstance(values, (list, tuple)) and len(values) == len(frequencies):
            ax.plot(frequencies, values, label=field_name, linewidth=1.5)

    ax.set_xlabel("Spatial Frequency (lp/mm)")
    ax.set_ylabel("MTF")
    ax.set_title("Modulation Transfer Function")
    ax.legend(loc="best", fontsize=8)
    ax.grid(True, alpha=0.3)

    buf = BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)
    buf.seek(0)
    img = base64.b64encode(buf.read()).decode()
    fig.clear()


    return f"data:image/png;base64,{img}"


def generate_spot_chart(spot_data: dict[str, Any] | None) -> str:
    """Generate spot diagram chart as base64 PNG.

    Args:
        spot_data: Dict with 'coordinates' (dict of field_name -> list of (x, y) tuples),
            'rms_radius' (dict of field_name -> float), and optionally 'airy_radius' (float).
            Returns placeholder if data is None or coordinates are empty.
    """
    if spot_data is None:
        return _placeholder_image("Spot Diagram Data not available")

    coordinates = spot_data.get("coordinates", {})
    rms_radius = spot_data.get("rms_radius", {})
    airy_radius = spot_data.get("airy_radius")

    if not coordinates:
        return _placeholder_image("Spot Diagram Data not available")

    fig = Figure(figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)

    colors = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b"]

    for idx, (field_name, spots) in enumerate(coordinates.items()):
        color = colors[idx % len(colors)]
        xs = []
        ys = []
        for spot in spots:
            if isinstance(spot, (list, tuple)) and len(spot) >= 2:
                xs.append(float(spot[0]))
                ys.append(float(spot[1]))
        ax.scatter(xs, ys, c=color, label=field_name, alpha=0.6, s=15)

    if airy_radius is not None and airy_radius > 0:
        circle = matplotlib.patches.Circle(
            (0, 0), airy_radius, fill=False, color="gray", linestyle="--", linewidth=1
        )
        ax.add_patch(circle)

    rms_values = list(rms_radius.values())
    if rms_values:
        max_rms = max(rms_values)
        if max_rms > 0:
            ax.set_xlim(-max_rms * 1.5, max_rms * 1.5)
            ax.set_ylim(-max_rms * 1.5, max_rms * 1.5)

    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Y (mm)")
    ax.set_title("Spot Diagram")
    ax.legend(loc="best", fontsize=8)
    ax.grid(True, alpha=0.3)
    ax.set_aspect("equal", adjustable="box")

    buf = BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)
    buf.seek(0)
    img = base64.b64encode(buf.read()).decode()
    fig.clear()


    return f"data:image/png;base64,{img}"


def generate_field_curvature_chart(data: dict[str, Any] | None) -> str:
    """Generate field curvature chart as base64 PNG.

    Args:
        data: Dict with 'field_angles' (list[float]), 'tangential' (list[float]),
            and 'sagittal' (list[float]). Returns placeholder if data is None
            or missing required keys.

    Returns:
        Base64-encoded PNG data URI string starting with 'data:image/png;base64,'.
    """
    if data is None:
        return _placeholder_image("Data not available")

    field_angles = data.get("field_angles", [])
    tangential = data.get("tangential", [])
    sagittal = data.get("sagittal", [])

    if not field_angles or (not tangential and not sagittal):
        return _placeholder_image("Data not available")

    fig = Figure(figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)

    if tangential:
        ax.plot(field_angles[: len(tangential)], tangential, label="Tangential", linewidth=1.5)
    if sagittal:
        ax.plot(field_angles[: len(sagittal)], sagittal, label="Sagittal", linewidth=1.5)

    ax.set_xlabel("Field Angle (deg)")
    ax.set_ylabel("Curvature")
    ax.set_title("Field Curvature")
    ax.legend(loc="best", fontsize=8)
    ax.grid(True, alpha=0.3)

    buf = BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)
    buf.seek(0)
    img = base64.b64encode(buf.read()).decode()
    fig.clear()


    return f"data:image/png;base64,{img}"


def _placeholder_image(message: str) -> str:
    """Generate a placeholder image with the given message.

    Args:
        message: Text to display in the placeholder image.

    Returns:
        Base64-encoded PNG data URI string.
    """
    fig = Figure(figsize=(6, 4), dpi=100)
    ax = fig.add_subplot(111)
    ax.text(0.5, 0.5, message, ha="center", va="center", fontsize=14, color="gray")
    ax.axis("off")

    buf = BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)
    buf.seek(0)
    img = base64.b64encode(buf.read()).decode()
    fig.clear()


    return f"data:image/png;base64,{img}"
