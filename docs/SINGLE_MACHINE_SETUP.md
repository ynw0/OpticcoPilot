# Single Machine Windows Setup

OpticCopilot runs on the same Windows machine as ANSYS Zemax OpticStudio. All
optical design, analysis, optimization, saving, and reporting must use the real
local ZOS-API.

## Requirements

- Windows with a valid OpticStudio license
- ANSYS Zemax OpticStudio with a valid ZOS-API capable license
- Python 3.11 or newer
- Project dependencies installed from this repository

If OpticStudio is not in a common install location, set
`OPTICCOPILOT_ZEMAX__INSTALLATION_PATH` in `.env` to the program directory that
directly contains `ZOSAPI.dll`.

## Install

```powershell
cd C:\OpticCopilot
pip install -e ".[dev,zemax,knowledge,web,report,llm]"
python -m opticcopilot check-env
```

## Verify ZOS-API

Headless automation:

```powershell
python -m opticcopilot connect --mode standalone
```

Interactive Extension:

1. Open OpticStudio.
2. Enable Programming > Interactive Extension.
3. Run:

```powershell
python -m opticcopilot connect --mode interactive
```

## Run The App

```powershell
opticcopilot serve
```

Open `http://127.0.0.1:8000`.

Use `/chat` or `/design` for natural-language optical design requests. Missing
critical inputs must produce a clarification request; they must not be guessed
silently.

## Acceptance Commands

```powershell
python -m compileall -f src
python -m pytest tests\integration\test_mvp_cooke_triplet.py -q -m integration
python -m pytest tests\integration\test_mvp_wide_angle.py -q -m integration
powershell -ExecutionPolicy Bypass -File scripts\run_ci.ps1 -FullIntegration
```

The full CI command runs real ZOS-API integration tests and should be executed
only on the licensed Windows machine.
