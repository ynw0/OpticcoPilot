# Zemax API Setup Guide

This guide walks through installing and verifying the Zemax ZOS-API integration for OpticCopilot on Windows.

---

## Prerequisites

Before you begin, confirm you have the following:

| Requirement | Details |
|-------------|---------|
| Operating System | Windows 10 or Windows 11 (64-bit) |
| Zemax OpticStudio | ANSYS Zemax OpticStudio with a valid ZOS-API capable license |
| Python | 3.11 or newer |
| Python.NET | `pythonnet>=3.0.0` (installed via `pip install -e ".[zemax]"`) |
| .NET Framework | Required by pythonnet; usually already present on modern Windows |

ZOS-API is only available on Windows. Linux and macOS users can still install OpticCopilot for development, testing, and report generation, but live Zemax connections will not be available.

---

## Step-by-Step Installation

### 1. Install ANSYS Zemax OpticStudio

Download and install OpticStudio from the ANSYS customer portal or your Zemax license administrator. Note the installation directory; the default is usually:

```
C:\Program Files\Ansys Zemax OpticStudio 2026 R1
```

Ensure your license is active. You can verify this by opening the OpticStudio GUI and checking the license status in the lower-right corner.

### 2. Create a Python 3.11 virtual environment

```bash
python3.11 -m venv .venv
.venv\Scripts\activate
```

### 3. Install OpticCopilot with Zemax support

From the project root:

```bash
pip install -e ".[dev,zemax]"
```

This installs:

- Core dependencies (`pydantic`, `structlog`, `lark`)
- Development tools (`pytest`, `ruff`, `mypy`)
- `pythonnet>=3.0.0` for .NET interop

If you are on Linux or macOS, the `zemax` extra will be skipped automatically because `pythonnet` is only installable on Windows. You can still run unit tests and use the report generator.

### 4. Set environment variables (optional)

If OpticStudio is installed in a non-standard location, set the path explicitly:

```bash
set OPTICCOPILOT_ZEMAX__INSTALLATION_PATH=C:\Path\To\OpticStudio
```

Or create a `.env` file in the project root:

```bash
OPTICCOPILOT_ZEMAX__INSTALLATION_PATH=C:\Path\To\OpticStudio
OPTICCOPILOT_ZEMAX__TIMEOUT_SECONDS=30
```

Use the OpticStudio program directory that directly contains `ZOSAPI.dll`, for
example `C:\Program Files\Ansys Zemax OpticStudio 2026 R1`. Do not use
`Documents\Zemax`; that is a Zemax data directory, not the application install
root.

---

## Environment Detection

OpticCopilot includes two ways to verify your setup before attempting a live connection.

### Option A: CLI command

```bash
opticcopilot check-env
```

Example output when everything is correctly configured:

```
Zemax Environment Detection
----------------------------------------
  Installed:     True
  DLL Path:      C:\Program Files\Ansys Zemax OpticStudio 2026 R1\ZOSAPI.dll
  Pythonnet:     3.0.4
  .NET Version:  4.8
  License:       Active
  API Compatible:True
----------------------------------------
```

### Option B: Standalone script

```bash
python scripts/check_zemax_env.py
```

This prints a JSON report and a human-readable summary, then exits with code `0` if all checks pass or `1` if anything is missing.

Example output:

```
============================================================
ZEMAX ENVIRONMENT DETECTION REPORT
============================================================

JSON Report:
----------------------------------------
{
  "zemax_installed": true,
  "dll_path": "C:\\Program Files\\Ansys Zemax OpticStudio 2026 R1\\ZOSAPI.dll",
  "pythonnet_version": "3.0.4",
  "dotnet_version": "4.8",
  "license_status": "Active",
  "api_compatible": true
}

Human-Readable Summary:
----------------------------------------
  Zemax OpticStudio: INSTALLED
  DLL Path: C:\Program Files\Ansys Zemax OpticStudio 2026 R1\ZOSAPI.dll
  Python.NET: v3.0.4
  .NET Framework: 4.8
  API Compatible: Yes
  License Status: Active

Result: ALL CHECKS PASSED
```

---

## Troubleshooting

### pythonnet not found

**Symptom:**

```
ImportError: No module named 'clr'
```

or

```
Zemax connection not available: No module named 'clr'
```

**Causes and solutions:**

1. You are not on Windows. Live ZOS-API connections require local Windows PowerShell/Python on the OpticStudio host.
2. pythonnet was not installed. Run `pip install pythonnet>=3.0.0` explicitly and confirm the install succeeds.
3. Your virtual environment is corrupted. Recreate it and reinstall.

### ZOS-API DLL not detected

**Symptom:**

```
ZemaxConnectionError: Failed to create Zemax application
```

or `check-env` shows `DLL Path: Not found`.

**Causes and solutions:**

1. **OpticStudio is not installed.** Install ANSYS Zemax OpticStudio.
2. **DLLs are in a non-standard path.** Set `OPTICCOPILOT_ZEMAX__INSTALLATION_PATH` to the folder containing `ZOSAPI.dll` and `ZOSAPI_Interfaces.dll`.
3. **Wrong path type.** `OPTICCOPILOT_ZEMAX__INSTALLATION_PATH` must point to the OpticStudio program directory that contains `ZOSAPI.dll`, not `Documents\Zemax`.

### License issues

**Symptom:**

`check-env` shows `License: Inactive` or `License: Not detected`, or the connection succeeds but analyses fail.

**Causes and solutions:**

1. **License is expired or not checked out.** Open the OpticStudio GUI and verify the license status.
2. **Network license server is unreachable.** Contact your license administrator.
3. **Standalone application still requires a valid license.** Even in standalone mode, OpticStudio validates the license on launch.

### Connection timeout

**Symptom:**

```
ZemaxConnectionError: Connection timed out
```

**Causes and solutions:**

1. **OpticStudio is already running and locked.** Close all OpticStudio processes in Task Manager and retry.
2. **Zemax is busy.** Wait a few seconds and retry.
3. **Timeout is too short.** Increase `OPTICCOPILOT_ZEMAX_TIMEOUT_SECONDS` (default is 30).

---

## Example Verification Commands

After installation, run these commands to confirm everything works end to end.

### 1. Check environment

```bash
opticcopilot check-env
```

### 2. Smoke-test the connection

```bash
opticcopilot connect --mode standalone
```

Expected output:

```
Successfully connected to Zemax (mode: standalone)
```

### 3. Run the Cooke Triplet example

```bash
PYTHONPATH=src python examples/cooke_triplet.py
```

Expected output:

```
Cooke Triplet design complete!
   Report: cooke_triplet_report.md
   System: cooke_triplet_50mm_f4.zmx
```

### 4. Run real ZOS-API acceptance tests

```bash
python -m pytest
```

These tests require Windows, pythonnet, Zemax OpticStudio, and for the
interactive connection test an open GUI with Interactive Extension enabled.

### 5. Run a specific integration file

```bash
pytest tests/integration/ -m integration -v
```

---

## Quick Reference

| Task | Command |
|------|---------|
| Check environment | `opticcopilot check-env` |
| Connect to Zemax | `opticcopilot connect --mode standalone` |
| Run MTF analysis | `opticcopilot analyze --system file.zmx --type mtf` |
| Run spot analysis | `opticcopilot analyze --system file.zmx --type spot` |
| Optimize a system | `opticcopilot optimize --system file.zmx --template cooke_triplet --cycles 50` |
| Generate report | `opticcopilot report --system file.zmx` |
| Print version | `opticcopilot version` |

---

## Further Reading

- `docs/architecture.md` for system design and module descriptions
- `examples/cooke_triplet.py` for a complete end-to-end design script
- `README.md` for project overview, installation, and roadmap
