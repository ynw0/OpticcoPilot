"""Unit tests for ZOS-API enum wrappers."""

from __future__ import annotations

from opticcopilot.zemax.enums import (
    AnalysisType,
    ApertureType,
    OptimizationAlgorithm,
)


class TestAnalysisType:
    """Tests for AnalysisType StrEnum."""

    def test_all_members_exist(self):
        """All expected AnalysisType members should exist."""
        members = list(AnalysisType)
        assert len(members) == 8
        assert AnalysisType.FFT_MTF in members
        assert AnalysisType.Spot_Diagram in members
        assert AnalysisType.Ray_Fan in members
        assert AnalysisType.Field_Curvature in members
        assert AnalysisType.Distortion in members
        assert AnalysisType.Wavefront in members
        assert AnalysisType.Seidel in members
        assert AnalysisType.Relative_Illumination in members

    def test_string_conversion(self):
        """AnalysisType members should convert to their string values."""
        assert str(AnalysisType.FFT_MTF) == "FFT_MTF"
        assert str(AnalysisType.Spot_Diagram) == "Spot_Diagram"
        assert str(AnalysisType.Ray_Fan) == "Ray_Fan"

    def test_value_access(self):
        """AnalysisType members should expose their string values."""
        assert AnalysisType.FFT_MTF.value == "FFT_MTF"
        assert AnalysisType.Wavefront.value == "Wavefront"

    def test_comparison_with_string(self):
        """AnalysisType members should compare equal to their string values."""
        assert AnalysisType.FFT_MTF == "FFT_MTF"
        assert AnalysisType.Distortion == "Distortion"

    def test_iteration(self):
        """AnalysisType should be iterable."""
        names = [member.name for member in AnalysisType]
        assert "FFT_MTF" in names
        assert "Relative_Illumination" in names


class TestApertureType:
    """Tests for ApertureType StrEnum."""

    def test_all_members_exist(self):
        """All expected ApertureType members should exist."""
        members = list(ApertureType)
        assert len(members) == 7
        assert ApertureType.FloatByStopSize in members
        assert ApertureType.EntrancePupilDiameter in members
        assert ApertureType.FloatByObjectSpaceNA in members
        assert ApertureType.FloatByImageSpaceFNumber in members
        assert ApertureType.ParaxialWorkingFNum in members
        assert ApertureType.ObjectConeAngle in members
        assert ApertureType.ObjectSpaceNA in members

    def test_string_conversion(self):
        """ApertureType members should convert to their string values."""
        assert str(ApertureType.FloatByStopSize) == "FloatByStopSize"
        assert str(ApertureType.EntrancePupilDiameter) == "EntrancePupilDiameter"

    def test_value_access(self):
        """ApertureType members should expose their string values."""
        assert ApertureType.ObjectSpaceNA.value == "ObjectSpaceNA"


class TestOptimizationAlgorithm:
    """Tests for OptimizationAlgorithm StrEnum."""

    def test_all_members_exist(self):
        """All expected OptimizationAlgorithm members should exist."""
        members = list(OptimizationAlgorithm)
        assert len(members) == 2
        assert OptimizationAlgorithm.DampedLeastSquares in members
        assert OptimizationAlgorithm.OrthogonalDescent in members

    def test_string_conversion(self):
        """OptimizationAlgorithm members should convert to their string values."""
        assert str(OptimizationAlgorithm.DampedLeastSquares) == "DampedLeastSquares"
        assert str(OptimizationAlgorithm.OrthogonalDescent) == "OrthogonalDescent"

    def test_value_access(self):
        """OptimizationAlgorithm members should expose their string values."""
        assert OptimizationAlgorithm.DampedLeastSquares.value == "DampedLeastSquares"


class TestEnumImportability:
    """Tests that enums can be imported without Zemax."""

    def test_importable_without_zemax(self):
        """Enums should be importable and usable without ZOS-API."""
        # Re-import to ensure no side effects from previous tests
        from opticcopilot.zemax.enums import (
            AnalysisType,
            ApertureType,
            OptimizationAlgorithm,
        )

        assert AnalysisType.FFT_MTF.value == "FFT_MTF"
        assert ApertureType.EntrancePupilDiameter.value == "EntrancePupilDiameter"
        assert OptimizationAlgorithm.OrthogonalDescent.value == "OrthogonalDescent"

    def test_enum_membership(self):
        """Enum membership checks should work with string values."""
        assert "FFT_MTF" in [member.value for member in AnalysisType]
        assert "Spot_Diagram" in [member.value for member in AnalysisType]
