# Quick Start Guide

Run OpticCopilot directly on the Windows machine that has Zemax OpticStudio.

## Prerequisites

- Windows
- Python >= 3.11
- Zemax OpticStudio installed with ZOS-API enabled
- `pythonnet`

## Install

The package uses optional dependency groups so you install only what you need.

**Core + web + reports:**

```bash
pip install -e ".[web,report]"
```

**Knowledge base (document ingestion and vector search):**

```bash
pip install -e ".[knowledge]"
```

**LLM agents (LiteLLM-backed agents):**

```bash
pip install -e ".[llm]"
```

## Verify Zemax

Use PowerShell:

```powershell
python -m opticcopilot check-env
python -m opticcopilot connect --mode standalone
```

For GUI attachment, open OpticStudio, enable Interactive Extension, then run:

```powershell
python -m opticcopilot connect --mode interactive
```

## Start the Server

Use the CLI shortcut:

```bash
opticcopilot serve
```

Or run Uvicorn directly:

```bash
python -m uvicorn opticcopilot.api.server:app --host 0.0.0.0 --port 8000
```

## Open the App

Point your browser to:

```
http://localhost:8000
```

## Key Pages

| Path | What you'll find |
|------|------------------|
| `/` | Landing page with project overview |
| `/chat` | AI chat interface |
| `/viewer` | Analysis charts and plots |
| `/projects` | Project management |
| `/report` | Report generation UI |
| `/design` | Optical design workspace |

## Generate Your First Report

Run this one-liner to confirm report generation works:

```bash
python -c "from opticcopilot.reports.generator import generate_report; print(generate_report('Test', {}, format='html')[:200])"
```

You should see the first 200 characters of an HTML report printed to the terminal.

## CLI Reference

List all available commands:

```bash
opticcopilot --help
```

## Environment Check

Verify your Zemax environment and dependencies:

```bash
python scripts/check_zemax_env.py
```

## Next Steps

- Browse the [API Reference](./API_REFERENCE.md) for endpoint details
- Read [architecture.md](./architecture.md) to understand how the pieces fit together
- Use [ZOSAPI_USAGE_MATRIX.md](./ZOSAPI_USAGE_MATRIX.md) when deciding which ZOS-API entry point to call
