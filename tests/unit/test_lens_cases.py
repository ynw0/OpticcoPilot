"""Unit tests for lens case library."""

from __future__ import annotations

import pytest

from opticcopilot.knowledge.lens_cases import list_lens_cases, load_lens_case


class TestLensCases:
    """Tests for lens case library functions."""

    def test_list_lens_cases_returns_five(self) -> None:
        cases = list_lens_cases()
        assert len(cases) >= 5, f"Expected at least 5 cases, got {len(cases)}"
        expected = {"cooke_triplet", "double_gauss", "fisheye", "telephoto", "wide_angle", "macro_lens", "widefield_endo", "telephoto_200mm"}
        assert set(cases).issuperset({"cooke_triplet", "double_gauss", "fisheye", "telephoto", "wide_angle"})

    def test_load_cooke_triplet(self) -> None:
        data = load_lens_case("cooke_triplet")
        assert data["name"] == "cooke_triplet"
        assert data["case"]["name"] == "Cooke Triplet"
        assert len(data["case"]["surfaces"]) == 6
        assert "EFFL" in str(data["merit"]["operands"])

    def test_load_double_gauss(self) -> None:
        data = load_lens_case("double_gauss")
        assert data["case"]["name"] == "Double Gauss"
        assert data["case"]["f_number"] == 2.0

    def test_load_wide_angle(self) -> None:
        data = load_lens_case("wide_angle")
        assert data["case"]["fov"] == 84.0

    def test_load_telephoto(self) -> None:
        data = load_lens_case("telephoto")
        assert data["case"]["focal_length"] == 200.0

    def test_load_fisheye(self) -> None:
        data = load_lens_case("fisheye")
        assert data["case"]["fov"] == 180.0

    def test_missing_case_raises(self) -> None:
        with pytest.raises(FileNotFoundError):
            load_lens_case("nonexistent")

    def test_report_content(self) -> None:
        data = load_lens_case("cooke_triplet")
        assert "MTF" in data["report"]
        assert "RMS" in data["report"]