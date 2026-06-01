"""Real ZOS-API tests for reflective mirror surface semantics."""

from __future__ import annotations

import pytest

from opticcopilot.zemax.surfaces import set_mirror

pytestmark = [pytest.mark.integration, pytest.mark.windows_only]


def test_set_mirror_uses_real_zemax_mirror_material(zemax_connection) -> None:
    system = zemax_connection.new_system()
    lde = system.LDE
    if int(lde.NumberOfSurfaces) < 4:
        lde.InsertNewSurfaceAt(1)
        lde.InsertNewSurfaceAt(2)

    lde.GetSurfaceAt(1).Radius = -200.0
    lde.GetSurfaceAt(1).Thickness = -100.0
    lde.GetSurfaceAt(2).Radius = 80.0
    lde.GetSurfaceAt(2).Thickness = 100.0

    primary = set_mirror(system, 1)
    secondary = set_mirror(system, 2)
    system.UpdateStatus()

    assert primary["reflective_semantics"] == "Material=MIRROR"
    assert secondary["reflective_semantics"] == "Material=MIRROR"
    assert str(lde.GetSurfaceAt(1).Material).upper() == "MIRROR"
    assert str(lde.GetSurfaceAt(2).Material).upper() == "MIRROR"
