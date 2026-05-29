#!/usr/bin/env python3
"""Standalone Zemax environment detection script."""

from __future__ import annotations

import json
import sys

sys.path.insert(0, "src")

from opticcopilot.zemax.env_detection import detect_zemax_environment


def main() -> int:
    """Detect Zemax environment and print report."""
    env = detect_zemax_environment()

    report = env.model_dump()

    print("=" * 60)
    print("ZEMAX ENVIRONMENT DETECTION REPORT")
    print("=" * 60)
    print()

    print("JSON Report:")
    print("-" * 40)
    print(json.dumps(report, indent=2))
    print()

    print("Human-Readable Summary:")
    print("-" * 40)
    _print_summary(env)
    print()

    all_checks_pass = (
        env.zemax_installed
        and env.dll_path is not None
        and env.pythonnet_version is not None
        and env.api_compatible
    )

    if all_checks_pass:
        print("Result: ALL CHECKS PASSED")
        return 0
    else:
        print("Result: SOME CHECKS FAILED")
        return 1


def _print_summary(env) -> None:
    """Print human-readable summary of detection results."""
    status = "INSTALLED" if env.zemax_installed else "NOT INSTALLED"
    print(f"  Zemax OpticStudio: {status}")

    if env.dll_path:
        print(f"  DLL Path: {env.dll_path}")
    else:
        print("  DLL Path: Not found")

    if env.pythonnet_version:
        print(f"  Python.NET: v{env.pythonnet_version}")
    else:
        print("  Python.NET: Not available")

    if env.dotnet_version:
        print(f"  .NET Framework: {env.dotnet_version}")
    else:
        print("  .NET Framework: Not detected")

    print(f"  API Compatible: {'Yes' if env.api_compatible else 'No'}")
    print(f"  License Status: {env.license_status}")

    if sys.platform != "win32":
        print()
        print("  Note: Zemax is only available on Windows.")
        print(f"  Current platform: {sys.platform}")


if __name__ == "__main__":
    sys.exit(main())