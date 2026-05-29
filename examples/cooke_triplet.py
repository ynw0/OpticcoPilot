"""Cooke Triplet end-to-end example for OpticCopilot.

Design, optimize, and analyze a 50mm F/4 Cooke Triplet lens.

This script demonstrates the complete OpticCopilot workflow:

    1. Connect to Zemax OpticStudio via ZOS-API
    2. Create a new optical system
    3. Configure aperture, wavelengths, and fields
    4. Build the Cooke Triplet lens surfaces
    5. Set glass materials (crown-flint-crown)
    6. Build a merit function for optimization
    7. Run local optimization (Damped Least Squares)
    8. Analyze performance (MTF and Spot Diagram)
    9. Generate a Markdown report
    10. Save the system to a .zmx file

The script can be run directly or imported as a module::

    # Run as script
    PYTHONPATH=src python examples/cooke_triplet.py

    # Import as module
    python -c "import examples.cooke_triplet; examples.cooke_triplet.main()"

On non-Windows systems (e.g. Linux), the script will gracefully handle the
missing Zemax connection and print a helpful message.
"""

from __future__ import annotations

import structlog
from decimal import Decimal

from opticcopilot import __version__
from opticcopilot.core.logging_config import setup_logging
from opticcopilot.core.types import LensSurface
from opticcopilot.reports.generator import generate_report
from opticcopilot.zemax.analysis import run_mtf, run_spot_diagram
from opticcopilot.zemax.connection import ZemaxConnection
from opticcopilot.zemax.enums import ApertureType
from opticcopilot.zemax.exceptions import ZemaxConnectionError, ZemaxSystemError
from opticcopilot.zemax.fields import make_equal_area_fields
from opticcopilot.zemax.materials import set_glass as set_glass_with_catalog
from opticcopilot.zemax.merit import build_merit_function
from opticcopilot.zemax.optimizer import run_local_optimization
from opticcopilot.zemax.surfaces import (
    add_surface,
    set_radius,
    set_thickness,
    set_variable,
)
from opticcopilot.zemax.system import set_aperture
from opticcopilot.zemax.wavelengths import set_wavelengths

logger = structlog.get_logger(__name__)

# Design wavelengths for visible light (d, F, C lines) in micrometers
_DESIGN_WAVELENGTHS = [0.58756180, 0.48613270, 0.65627250]

# Realistic starting parameters for a 50mm f/4 Cooke Triplet.
# Configuration: Crown (positive) – Flint (negative) – Crown (positive)
#
# Surface numbering in Zemax LDE:
#   0  Object (infinity)
#   1  Lens 1 front  (N-BK7,  positive)
#   2  Lens 1 back   (air)
#   3  Lens 2 front  (N-SF2,  negative)
#   4  Lens 2 back   (air)
#   5  Lens 3 front  (N-BK7,  positive)
#   6  Lens 3 back   (air)
#   7  Image plane
_LENS_SURFACES: list[LensSurface] = [
    LensSurface(
        curvature_radius=Decimal("0"),
        thickness=Decimal("0"),
        material="",
        semi_diameter=Decimal("6.25"),
        comment="Object",
    ),
    LensSurface(
        curvature_radius=Decimal("35.0"),
        thickness=Decimal("5.0"),
        material="N-BK7",
        semi_diameter=Decimal("6.5"),
        comment="Lens 1 front (N-BK7)",
    ),
    LensSurface(
        curvature_radius=Decimal("120.0"),
        thickness=Decimal("2.0"),
        material="",
        semi_diameter=Decimal("6.5"),
        comment="Lens 1 back",
    ),
    LensSurface(
        curvature_radius=Decimal("-30.0"),
        thickness=Decimal("2.0"),
        material="N-SF2",
        semi_diameter=Decimal("5.5"),
        comment="Lens 2 front (N-SF2)",
    ),
    LensSurface(
        curvature_radius=Decimal("30.0"),
        thickness=Decimal("8.0"),
        material="",
        semi_diameter=Decimal("5.5"),
        comment="Lens 2 back",
    ),
    LensSurface(
        curvature_radius=Decimal("120.0"),
        thickness=Decimal("4.0"),
        material="N-BK7",
        semi_diameter=Decimal("6.5"),
        comment="Lens 3 front (N-BK7)",
    ),
    LensSurface(
        curvature_radius=Decimal("-35.0"),
        thickness=Decimal("40.0"),
        material="",
        semi_diameter=Decimal("6.5"),
        comment="Lens 3 back",
    ),
    LensSurface(
        curvature_radius=Decimal("0"),
        thickness=Decimal("0"),
        material="",
        semi_diameter=Decimal("10.0"),
        comment="Image",
    ),
]

# Surface parameters to vary during optimization.
# We optimize all radii and air spaces.
_OPTIMIZATION_VARIABLES: list[tuple[int, str]] = [
    (1, "radius"),
    (2, "radius"),
    (3, "radius"),
    (4, "radius"),
    (5, "radius"),
    (6, "radius"),
    (2, "thickness"),  # air space between lens 1 and lens 2
    (4, "thickness"),  # air space between lens 2 and lens 3
    (6, "thickness"),  # back focal length (air space before image)
]


def _build_lens_surfaces(system: object) -> None:
    """Insert Cooke Triplet surfaces into the optical system."""
    # A fresh Zemax system already has an Object surface (0) and Image surface (1).
    # We update the Object surface, then insert the 6 lens surfaces between them.
    logger.info("Building Cooke Triplet lens surfaces")

    # Update object surface (position 0)
    obj = _LENS_SURFACES[0]
    set_radius(system, 0, float(obj.curvature_radius))
    set_thickness(system, 0, float(obj.thickness))

    # Insert lens surfaces at positions 1-6
    for i in range(1, 7):
        add_surface(system, _LENS_SURFACES[i], i)

    # Update image surface (now at position 7 after 6 insertions)
    img = _LENS_SURFACES[7]
    set_radius(system, 7, float(img.curvature_radius))
    set_thickness(system, 7, float(img.thickness))

    logger.info("Lens surfaces built", total_surfaces=8)


def _set_optimization_variables(system: object) -> None:
    """Mark surface parameters as variables for the optimizer."""
    logger.info("Setting optimization variables")
    for position, param in _OPTIMIZATION_VARIABLES:
        set_variable(system, position, param)
    logger.info("Optimization variables set", count=len(_OPTIMIZATION_VARIABLES))


def main() -> int:
    """Run the full Cooke Triplet design workflow.

    Returns:
        Exit code (0 on success, 1 on error).
    """
    setup_logging("development")
    logger.info("opticcopilot.cooke_triplet", version=__version__)

    try:
        # ------------------------------------------------------------------
        # 1. Connect to Zemax
        # ------------------------------------------------------------------
        conn = ZemaxConnection()
        conn.connect(mode="standalone")

        # ------------------------------------------------------------------
        # 2. Create new system
        # ------------------------------------------------------------------
        system = conn.new_system()

        # ------------------------------------------------------------------
        # 3. Configure system
        # ------------------------------------------------------------------
        # Entrance pupil diameter = focal length / F-number = 50 / 4 = 12.5 mm
        set_aperture(system, ApertureType.EntrancePupilDiameter, 12.5)

        # d, F, and C lines for chromatic correction
        set_wavelengths(system, _DESIGN_WAVELENGTHS)

        # Three field points: on-axis, 0.7 field, and full field (20 deg max)
        make_equal_area_fields(system, num_fields=3, max_angle=20.0)

        # ------------------------------------------------------------------
        # 4. Build Cooke Triplet lens surfaces
        # ------------------------------------------------------------------
        _build_lens_surfaces(system)

        # ------------------------------------------------------------------
        # 5. Ensure glass catalogs are available
        # ------------------------------------------------------------------
        # N-BK7 and N-SF2 are in the SCHOTT catalog by default.
        # Explicitly set glasses on the front surfaces (back surfaces inherit air).
        set_glass_with_catalog(system, surface_position=1, glass_name="N-BK7")
        set_glass_with_catalog(system, surface_position=3, glass_name="N-SF2")
        set_glass_with_catalog(system, surface_position=5, glass_name="N-BK7")

        # ------------------------------------------------------------------
        # 5.5 Set optimization variables
        # ------------------------------------------------------------------
        _set_optimization_variables(system)

        # ------------------------------------------------------------------
        # 6. Build merit function
        # ------------------------------------------------------------------
        build_merit_function(
            system,
            template_name="cooke_triplet",
            constraints={"efl": 50.0, "f_number": 4.0},
        )

        # ------------------------------------------------------------------
        # 7. Optimize
        # ------------------------------------------------------------------
        opt_result = run_local_optimization(
            system,
            algorithm="damped_least_squares",
            max_cycles=10,
        )

        # ------------------------------------------------------------------
        # 8. Analyze
        # ------------------------------------------------------------------
        mtf = run_mtf(system, sampling="32x32")
        spot = run_spot_diagram(system)

        # ------------------------------------------------------------------
        # 9. Generate report
        # ------------------------------------------------------------------
        analyses = {"mtf": mtf, "spot": spot}
        report = generate_report(
            "Cooke Triplet - 50mm F/4",
            analyses,
            optimization=opt_result,
            output_path="cooke_triplet_report.md",
        )
        logger.info("Report generated", path="cooke_triplet_report.md")

        # ------------------------------------------------------------------
        # 10. Save system
        # ------------------------------------------------------------------
        conn.save_system("cooke_triplet_50mm_f4.zmx")
        logger.info("System saved", path="cooke_triplet_50mm_f4.zmx")

        # ------------------------------------------------------------------
        # 11. Disconnect
        # ------------------------------------------------------------------
        conn.disconnect()

        logger.info("opticcopilot.cooke_triplet_complete")
        print("\n[OK] Cooke Triplet design complete!")
        print("   Report: cooke_triplet_report.md")
        print("   System: cooke_triplet_50mm_f4.zmx")

    except ZemaxConnectionError as exc:
        print(f"\n[ERROR] Cannot connect to Zemax: {exc}")
        print("This example requires Zemax OpticStudio on Windows.")
        print(
            f"OpticCopilot v{__version__} is installed correctly — "
            "this is expected on non-Windows systems."
        )
        return 1
    except ZemaxSystemError as exc:
        print(f"\n[ERROR] Zemax system error: {exc}")
        return 1
    except Exception as exc:
        print(f"\n[ERROR] Unexpected error: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    exit(main())
