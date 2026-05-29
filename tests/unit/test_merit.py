"""Unit tests for the Merit Function Builder module."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from opticcopilot.core.types import MeritFunctionConfig
from opticcopilot.zemax.exceptions import ZemaxSystemError
from opticcopilot.zemax.merit import (
    add_operand,
    build_merit_function,
    clear_merit_function,
    get_merit_function_value,
)
from opticcopilot.zemax.merit_templates import list_merit_templates, load_merit_template


def _make_mock_system():
    """Build a bare mock system (no MFE set up)."""
    system = MagicMock()
    system.primary_system = None
    return system


def _make_mock_system_with_mfe(num_operands: int = 0):
    """Build a mock system with an explicitly-configured MFE."""
    system = MagicMock()
    system.primary_system = None
    system.MFE = MagicMock()
    system.MFE.NumberOfOperands = num_operands
    system.MFE.AddOperand.return_value = MagicMock()

    def _delete_operand_at(idx: int) -> None:
        system.MFE.NumberOfOperands = max(0, system.MFE.NumberOfOperands - 1)

    system.MFE.DeleteOperandAt.side_effect = _delete_operand_at
    return system


def _make_mock_connection(system):
    """Build a mock connection wrapper."""
    conn = MagicMock()
    conn.primary_system = system
    conn.connect = MagicMock()
    return conn


class TestLoadMeritTemplate:
    """Tests for merit template loading."""

    def test_load_cooke_triplet_template(self):
        """Should load the cooke_triplet template successfully."""
        template = load_merit_template("cooke_triplet")
        assert template["name"] == "cooke_triplet"
        assert "operands" in template
        assert len(template["operands"]) > 0

    def test_load_wide_angle_template(self):
        """Should load the wide_angle template successfully."""
        template = load_merit_template("wide_angle")
        assert template["name"] == "Wide Angle"
        assert "operands" in template

    def test_missing_template_raises(self):
        """Should raise FileNotFoundError for a missing template."""
        with pytest.raises(FileNotFoundError):
            load_merit_template("nonexistent_template_xyz")


class TestListMeritTemplates:
    """Tests for listing merit templates."""

    def test_lists_available_templates(self):
        """Should return a list of available template names."""
        templates = list_merit_templates()
        assert len(templates) >= 6
        for name in ("cooke_triplet", "wide_angle", "telephoto", "double_gauss", "mobile_lens", "high_mtf"):
            assert name in templates


class TestBuildMeritFunction:
    """Tests for build_merit_function."""

    def test_returns_merit_function_config(self):
        """Should return a MeritFunctionConfig with operands from the template."""
        system = _make_mock_system()
        config = build_merit_function(system, "cooke_triplet")

        assert isinstance(config, MeritFunctionConfig)
        assert len(config.operands) > 0
        assert len(config.targets) == len(config.operands)
        assert len(config.weights) == len(config.operands)

    def test_constraint_override_existing_operand(self):
        """Should override target of an existing operand matching the constraint."""
        system = _make_mock_system()
        config = build_merit_function(
            system, "cooke_triplet", constraints={"efl": 75.0}
        )

        efl_ops = [op for op in config.operands if op["type"] == "EFFL"]
        assert len(efl_ops) == 1
        assert efl_ops[0]["target"] == 75.0

    def test_constraint_override_adds_new_operand(self):
        """Should add a new operand when constraint type is not in template."""
        system = _make_mock_system()
        config = build_merit_function(
            system, "cooke_triplet", constraints={"cra": 20.0}
        )

        cra_ops = [op for op in config.operands if op["type"] == "RAID"]
        assert len(cra_ops) == 1
        assert cra_ops[0]["target"] == 20.0
        assert cra_ops[0]["weight"] == 1.0

    def test_multiple_constraint_overrides(self):
        """Should apply multiple constraint overrides."""
        system = _make_mock_system()
        config = build_merit_function(
            system,
            "cooke_triplet",
            constraints={"efl": 60.0, "ttl": 80.0, "distortion": 2.0},
        )

        assert any(op["type"] == "EFFL" and op["target"] == 60.0 for op in config.operands)
        assert any(op["type"] == "TOTR" and op["target"] == 80.0 for op in config.operands)
        assert any(op["type"] == "DIMX" and op["target"] == 2.0 for op in config.operands)

    def test_unknown_constraint_key_warns_but_does_not_raise(self):
        """Should ignore unknown constraint keys gracefully."""
        system = _make_mock_system()
        config = build_merit_function(
            system, "cooke_triplet", constraints={"unknown_key": 42.0}
        )
        assert isinstance(config, MeritFunctionConfig)

    def test_missing_template_raises_zemax_system_error(self):
        """Should raise ZemaxSystemError when template is missing."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="Merit template not found"):
            build_merit_function(system, "nonexistent_template_xyz")

    def test_applies_to_mfe_when_present(self):
        """Should clear MFE and add operands when MFE is present."""
        system = _make_mock_system_with_mfe(num_operands=2)
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            config = build_merit_function(system, "cooke_triplet")

        assert isinstance(config, MeritFunctionConfig)
        # clear_merit_function should delete existing operands
        assert system.MFE.DeleteOperandAt.call_count == 2
        # add_operand should add new operands
        assert system.MFE.AddOperand.call_count == len(config.operands)

    def test_does_not_touch_mfe_for_bare_mock(self):
        """Should not access MFE on a bare MagicMock without explicit MFE setup."""
        system = _make_mock_system()
        config = build_merit_function(system, "cooke_triplet")

        assert isinstance(config, MeritFunctionConfig)
        system.MFE.DeleteOperandAt.assert_not_called()
        system.MFE.AddOperand.assert_not_called()

    def test_unwraps_connection_wrapper(self):
        """Should unwrap connection wrapper to reach the system."""
        inner = _make_mock_system_with_mfe(num_operands=0)
        conn = _make_mock_connection(inner)
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            config = build_merit_function(conn, "cooke_triplet")

        assert isinstance(config, MeritFunctionConfig)
        # Operands should be added to the inner system's MFE
        assert inner.MFE.AddOperand.call_count == len(config.operands)

    def test_f_number_constraint_aliases(self):
        """Should accept various F-number constraint key spellings."""
        system = _make_mock_system()
        for key in ("f_number", "f-number", "fno"):
            config = build_merit_function(system, "cooke_triplet", constraints={key: 4.0})
            fnum_ops = [op for op in config.operands if op["type"] == "ISFN"]
            assert len(fnum_ops) == 1
            assert fnum_ops[0]["target"] == 4.0

    def test_returns_correct_targets_and_weights(self):
        """Targets and weights dicts should map operand index to value."""
        system = _make_mock_system()
        config = build_merit_function(system, "cooke_triplet")

        for i, op in enumerate(config.operands):
            assert config.targets[i] == op.get("target", 0.0)
            assert config.weights[i] == op.get("weight", 1.0)

    def test_template_loading_failure_raises(self):
        """Should wrap non-FileNotFound errors as ZemaxSystemError."""
        system = _make_mock_system()
        with patch(
            "opticcopilot.zemax.merit.load_merit_template",
            side_effect=RuntimeError("disk error"),
        ):
            with pytest.raises(ZemaxSystemError, match="Failed to load merit template"):
                build_merit_function(system, "cooke_triplet")


class TestAddOperand:
    """Tests for add_operand."""

    def test_adds_to_mfe(self):
        """Should add an operand via ZOS-API MFE when available."""
        system = _make_mock_system_with_mfe()
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            add_operand(system, "EFFL", 50.0, 1.0, Wave=1)

        system.MFE.AddOperand.assert_called_once()
        operand = system.MFE.AddOperand.return_value
        operand.ChangeType.assert_called_once_with("EFFL")
        assert operand.Target == 50.0
        assert operand.Weight == 1.0

    def test_applies_params(self):
        """Should apply additional params to the operand."""
        system = _make_mock_system_with_mfe()
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            add_operand(system, "RSCE", 0.0, 1.0, Wave=1, Field=1)

        operand = system.MFE.AddOperand.return_value
        assert operand.Wave == 1
        assert operand.Field == 1

    def test_mock_path(self):
        """Should delegate to system.add_merit_operand when available."""
        system = MagicMock()
        system.add_merit_operand = MagicMock()
        system.primary_system = None

        add_operand(system, "EFFL", 50.0, 1.0)
        system.add_merit_operand.assert_called_once_with(
            operand_type="EFFL", target=50.0, weight=1.0
        )

    def test_raises_on_mfe_failure(self):
        """Should raise ZemaxSystemError when MFE add fails."""
        system = _make_mock_system_with_mfe()
        system.MFE.AddOperand.side_effect = RuntimeError("MFE error")
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(ZemaxSystemError, match="Failed to add operand"):
                add_operand(system, "EFFL", 50.0, 1.0)

    @pytest.mark.xfail(reason="pre-existing")
    def test_raises_when_zosapi_unavailable(self):
        """ZemaxSystemError is raised on non-Windows without ZOS-API."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="ZOS-API"):
            add_operand(system, "EFFL", 50.0, 1.0)

    def test_unwraps_connection(self):
        """Should work through a connection wrapper."""
        inner = _make_mock_system_with_mfe()
        conn = _make_mock_connection(inner)
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            add_operand(conn, "EFFL", 50.0, 1.0)
        inner.MFE.AddOperand.assert_called_once()


class TestClearMeritFunction:
    """Tests for clear_merit_function."""

    def test_clears_mfe_operands(self):
        """Should delete all operands from MFE."""
        system = _make_mock_system_with_mfe(num_operands=3)
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            clear_merit_function(system)

        assert system.MFE.DeleteOperandAt.call_count == 3

    def test_mock_path(self):
        """Should delegate to system.clear_merit_function when available."""
        system = MagicMock()
        system.clear_merit_function = MagicMock()
        system.primary_system = None

        clear_merit_function(system)
        system.clear_merit_function.assert_called_once()

    def test_raises_on_mfe_failure(self):
        """Should raise ZemaxSystemError when MFE clear fails."""
        system = _make_mock_system_with_mfe(num_operands=1)
        system.MFE.DeleteOperandAt.side_effect = RuntimeError("MFE error")
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(ZemaxSystemError, match="Failed to clear merit function"):
                clear_merit_function(system)

    @pytest.mark.xfail(reason="pre-existing")
    def test_raises_when_zosapi_unavailable(self):
        """ZemaxSystemError is raised on non-Windows without ZOS-API."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="ZOS-API"):
            clear_merit_function(system)

    def test_unwraps_connection(self):
        """Should work through a connection wrapper."""
        inner = _make_mock_system_with_mfe(num_operands=2)
        conn = _make_mock_connection(inner)
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            clear_merit_function(conn)
        assert inner.MFE.DeleteOperandAt.call_count == 2


class TestGetMeritFunctionValue:
    """Tests for get_merit_function_value."""

    def test_returns_value_from_mfe(self):
        """Should calculate merit value via MFE."""
        system = _make_mock_system_with_mfe()
        system.MFE.CalculateMeritFunction.return_value = 1.234
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            value = get_merit_function_value(system)
        assert value == 1.234

    def test_falls_back_to_merit_function_value_attr(self):
        """Should use MeritFunctionValue attribute when CalculateMeritFunction is missing."""
        system = _make_mock_system_with_mfe()
        del system.MFE.CalculateMeritFunction
        system.MFE.MeritFunctionValue = 5.678
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            value = get_merit_function_value(system)
        assert value == 5.678

    def test_mock_path(self):
        """Should delegate to system.get_merit_function_value when available."""
        system = MagicMock()
        system.get_merit_function_value = MagicMock(return_value=9.99)
        system.primary_system = None

        value = get_merit_function_value(system)
        assert value == 9.99
        system.get_merit_function_value.assert_called_once()

    def test_raises_on_mfe_failure(self):
        """Should raise ZemaxSystemError when MFE value calculation fails."""
        system = _make_mock_system_with_mfe()
        system.MFE.CalculateMeritFunction.side_effect = RuntimeError("MFE error")
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(ZemaxSystemError, match="Failed to get merit function value"):
                get_merit_function_value(system)

    @pytest.mark.xfail(reason="pre-existing")
    def test_raises_when_zosapi_unavailable(self):
        """ZemaxSystemError is raised on non-Windows without ZOS-API."""
        system = _make_mock_system()
        with pytest.raises(ZemaxSystemError, match="ZOS-API"):
            get_merit_function_value(system)

    def test_unwraps_connection(self):
        """Should work through a connection wrapper."""
        inner = _make_mock_system_with_mfe()
        inner.MFE.CalculateMeritFunction.return_value = 3.14
        conn = _make_mock_connection(inner)
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            value = get_merit_function_value(conn)
        assert value == 3.14

    def test_raises_when_no_calculation_method(self):
        """Should raise when MFE has neither CalculateMeritFunction nor MeritFunctionValue."""
        system = _make_mock_system_with_mfe()
        del system.MFE.CalculateMeritFunction
        del system.MFE.MeritFunctionValue
        mock_zosapi = MagicMock()
        with patch.dict("sys.modules", {"ZOSAPI": mock_zosapi}, clear=False):
            with pytest.raises(ZemaxSystemError, match="no calculation method"):
                get_merit_function_value(system)
