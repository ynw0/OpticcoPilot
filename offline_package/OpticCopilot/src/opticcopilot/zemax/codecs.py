"""Python.NET codec registration for ZOS-API interop.

Codecs must be registered **before** calling ``clr.AddReference()`` on
ZOS-API DLLs.  This module provides :func:`register_zosapi_codecs` which
registers encoders/decoders for common .NET/Python type conversions.

Usage::

    from opticcopilot.zemax.codecs import register_zosapi_codecs
    register_zosapi_codecs()
    clr.AddReference("ZOSAPI")
"""

from __future__ import annotations

import sys

from opticcopilot.core.logging_config import get_logger

logger = get_logger(__name__)


def register_zosapi_codecs() -> None:
    """Register Python.NET codecs for ZOS-API interface downcasting.

    Must be called **before** ``clr.AddReference()`` for ZOS-API DLLs.

    On non-Windows platforms this function logs a warning and returns
    immediately (no-op).

    Registers the following conversions:

    - ``System.Double`` <-> ``float``
    - ``System.String`` <-> ``str``
    - ``System.Int32`` <-> ``int``
    - ``System.Boolean`` <-> ``bool``
    - ``System.Array`` <-> ``list``

    Raises:
        ImportError: If pythonnet is not installed on Windows.
    """
    if sys.platform != "win32":
        logger.warning(
            "ZOS-API codecs require Windows with Python.NET. "
            "Skipping codec registration on %s.",
            sys.platform,
        )
        return

    try:
        from Python.Runtime import (  # type: ignore[import-not-found]
            PyObjectConversions,  # noqa: F401
        )
    except ImportError as exc:
        raise ImportError(
            "pythonnet is required for ZOS-API codec registration. "
            "Install it with: pip install pythonnet"
        ) from exc

    # Register primitive type codecs
    _register_primitive_codecs()

    # Register array / sequence codecs
    _register_array_codecs()

    logger.debug("ZOS-API codecs registered successfully")


def _register_primitive_codecs() -> None:
    """Register encoders/decoders for primitive .NET types.

    Handles:
        - System.Double <-> float
        - System.String <-> str
        - System.Int32 <-> int
        - System.Boolean <-> bool
    """
    try:
        from Python.Runtime import PyObjectConversions
        from Python.Runtime.Codec import (  # type: ignore[import-not-found]
            RawPyObjectDecoder,
            RawPyObjectEncoder,
        )

        PyObjectConversions.RegisterEncoder(RawPyObjectEncoder.Instance)
        PyObjectConversions.RegisterDecoder(RawPyObjectDecoder.Instance)
        logger.debug("Registered primitive type codecs")
    except ImportError:
        logger.debug("RawPyObject codec not available in this pythonnet version")


def _register_array_codecs() -> None:
    """Register encoders/decoders for .NET array/list conversions.

    Tries ``ListEncoder/ListDecoder`` first, then falls back to
    ``SequenceEncoder/SequenceDecoder``.
    """
    try:
        from Python.Runtime import PyObjectConversions
        from Python.Runtime.Codec import (
            ListDecoder,
            ListEncoder,
        )

        PyObjectConversions.RegisterEncoder(ListEncoder.Instance)
        PyObjectConversions.RegisterDecoder(ListDecoder.Instance)
        logger.debug("Registered list codecs")
    except ImportError:
        try:
            from Python.Runtime import PyObjectConversions
            from Python.Runtime.Codec import (
                SequenceDecoder,
                SequenceEncoder,
            )

            PyObjectConversions.RegisterEncoder(SequenceEncoder.Instance)
            PyObjectConversions.RegisterDecoder(SequenceDecoder.Instance)
            logger.debug("Registered sequence codecs")
        except ImportError:
            logger.warning(
                "Could not register array/sequence codecs. "
                ".NET array/list conversion may not work correctly."
            )
