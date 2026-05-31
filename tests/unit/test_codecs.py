"""Unit tests for ZOS-API codec registration."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest
from structlog.testing import capture_logs

from opticcopilot.zemax.codecs import register_zosapi_codecs


class TestRegisterZosapiCodecs:
    """Tests for register_zosapi_codecs function."""

    def test_is_callable(self):
        """register_zosapi_codecs should be callable."""
        assert callable(register_zosapi_codecs)

    @patch.object(sys, "platform", "linux")
    def test_no_op_on_linux(self):
        """register_zosapi_codecs should be a no-op on Linux."""
        with capture_logs() as logs:
            register_zosapi_codecs()
        assert logs == [] or any("Skipping codec registration" in e.get("event", "") for e in logs)

    @patch.object(sys, "platform", "darwin")
    def test_no_op_on_macos(self):
        """register_zosapi_codecs should be a no-op on macOS."""
        with capture_logs() as logs:
            register_zosapi_codecs()
        assert logs == [] or any("Skipping codec registration" in e.get("event", "") for e in logs)

    @patch.object(sys, "platform", "win32")
    @patch.dict("sys.modules", {"Python.Runtime": None}, clear=False)
    def test_raises_on_windows_without_pythonnet(self):
        """register_zosapi_codecs should raise ImportError on Windows without pythonnet."""
        with pytest.raises(ImportError, match="pythonnet is required"):
            register_zosapi_codecs()

    @patch.object(sys, "platform", "win32")
    def test_registers_codecs_on_windows(self):
        """register_zosapi_codecs should register codecs on Windows with pythonnet."""
        mock_pyobj_conversions = MagicMock()
        mock_list_encoder = MagicMock()
        mock_list_decoder = MagicMock()
        mock_raw_encoder = MagicMock()
        mock_raw_decoder = MagicMock()

        mock_python_runtime = MagicMock()
        mock_python_runtime.PyObjectConversions = mock_pyobj_conversions

        mock_codec_module = MagicMock()
        mock_codec_module.ListEncoder = mock_list_encoder
        mock_codec_module.ListDecoder = mock_list_decoder
        mock_codec_module.RawPyObjectEncoder = mock_raw_encoder
        mock_codec_module.RawPyObjectDecoder = mock_raw_decoder

        mock_python_runtime.Codec = mock_codec_module

        mock_modules = {
            "Python.Runtime": mock_python_runtime,
            "Python.Runtime.Codec": mock_codec_module,
        }

        with patch.dict("sys.modules", mock_modules, clear=False):
            register_zosapi_codecs()

        mock_pyobj_conversions.RegisterEncoder.assert_any_call(
            mock_raw_encoder.Instance
        )
        mock_pyobj_conversions.RegisterDecoder.assert_any_call(
            mock_raw_decoder.Instance
        )
        mock_pyobj_conversions.RegisterEncoder.assert_any_call(
            mock_list_encoder.Instance
        )
        mock_pyobj_conversions.RegisterDecoder.assert_any_call(
            mock_list_decoder.Instance
        )

    @patch.object(sys, "platform", "win32")
    def test_fallback_sequence_codecs(self):
        """register_zosapi_codecs should fall back to Sequence codecs when List is unavailable."""
        mock_pyobj_conversions = MagicMock()
        mock_seq_encoder = MagicMock()
        mock_seq_decoder = MagicMock()

        mock_python_runtime = MagicMock()
        mock_python_runtime.PyObjectConversions = mock_pyobj_conversions

        # Only Sequence codecs are available; restrict spec so ListEncoder
        # is not auto-created by MagicMock.
        mock_codec_module = MagicMock(spec=["SequenceEncoder", "SequenceDecoder"])
        mock_codec_module.SequenceEncoder = mock_seq_encoder
        mock_codec_module.SequenceDecoder = mock_seq_decoder

        mock_python_runtime.Codec = mock_codec_module

        mock_modules = {
            "Python.Runtime": mock_python_runtime,
            "Python.Runtime.Codec": mock_codec_module,
        }

        with patch.dict("sys.modules", mock_modules, clear=False):
            register_zosapi_codecs()

        mock_pyobj_conversions.RegisterEncoder.assert_any_call(
            mock_seq_encoder.Instance
        )
        mock_pyobj_conversions.RegisterDecoder.assert_any_call(
            mock_seq_decoder.Instance
        )
