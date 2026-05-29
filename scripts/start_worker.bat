@echo off
REM =============================================================================
REM OpticCopilot Zemax Worker - Manual Launch Script
REM =============================================================================
REM This script launches the Zemax Worker for manual testing or development.
REM
REM Environment Variables:
REM   OPTICCOPILOT_WORKER_HOST   - Host interface to bind (default: 0.0.0.0)
REM   OPTICCOPILOT_WORKER_PORT  - TCP port to listen on (default: 8001)
REM   OPTICCOPILOT_WORKER_TIMEOUT - Request timeout in seconds (default: 120)
REM   OPTICCOPILOT_WORKER_ENABLED - Whether worker is enabled (default: true)
REM   OPTICCOPILOT_WORKER_ZEMAX_MODE - Zemax connection mode (default: standalone)
REM
REM Usage:
REM   Run this script from the project root directory (where pyproject.toml is).
REM   The script will activate the Python virtual environment before launching.
REM =============================================================================

setlocal EnableDelayedExpansion

REM Set default environment variables
SET OPTICCOPILOT_WORKER_HOST=0.0.0.0
SET OPTICCOPILOT_WORKER_PORT=8001
SET OPTICCOPILOT_WORKER_TIMEOUT=120
SET OPTICCOPILOT_WORKER_ENABLED=true
SET OPTICCOPILOT_WORKER_ZEMAX_MODE=standalone

REM Window title
title OpticCopilot Zemax Worker

echo =============================================================================
echo OpticCopilot Zemax Worker
echo =============================================================================
echo Host:      %OPTICCOPILOT_WORKER_HOST%
echo Port:      %OPTICCOPILOT_WORKER_PORT%
echo Timeout:   %OPTICCOPILOT_WORKER_TIMEOUT%
echo Enabled:   %OPTICCOPILOT_WORKER_ENABLED%
echo ZemaxMode: %OPTICCOPILOT_WORKER_ZEMAX_MODE%
echo =============================================================================
echo.

REM Find and activate Python virtual environment
SET VENV_ACTIVATED=0
SET VENV_PATH=

IF EXIST ".venv\Scripts\activate.bat" (
    SET "VENV_PATH=.venv\Scripts\activate.bat"
    SET "VENV_ACTIVATED=1"
) ELSE IF EXIST "venv\Scripts\activate.bat" (
    SET "VENV_PATH=venv\Scripts\activate.bat"
    SET "VENV_ACTIVATED=1"
) ELSE IF EXIST ".venv\bin\activate.bat" (
    SET "VENV_PATH=.venv\bin\activate.bat"
    SET "VENV_ACTIVATED=1"
) ELSE IF EXIST "venv\bin\activate.bat" (
    SET "VENV_PATH=venv\bin\activate.bat"
    SET "VENV_ACTIVATED=1"
)

IF "%VENV_ACTIVATED%"=="0" (
    echo ERROR: Virtual environment not found.
    echo Please ensure a venv exists in one of these locations:
    echo   - .venv\Scripts\activate.bat
    echo   - venv\Scripts\activate.bat
    echo   - .venv\bin\activate.bat
    echo   - venv\bin\activate.bat
    echo.
    echo Alternatively, manually install dependencies with:
    echo   pip install -e ".[web]" (for MCP server with SSE transport)
    echo.
    pause
    EXIT /B 1
)

echo Activating virtual environment: %VENV_PATH%
call "%VENV_PATH%"

REM Verify Python installation
python --version >nul 2>&1
IF ERRORLEVEL 1 (
    echo ERROR: Python not found in virtual environment.
    pause
    EXIT /B 1
)

REM Launch the Zemax Worker
echo.
echo Starting Zemax Worker...
echo Command: python -m opticcopilot.worker.zemax_worker --host %OPTICCOPILOT_WORKER_HOST% --port %OPTICCOPILOT_WORKER_PORT%
echo.
echo Press Ctrl+C to stop the worker.
echo =============================================================================

python -m opticcopilot.worker.zemax_worker --host %OPTICCOPILOT_WORKER_HOST% --port %OPTICCOPILOT_WORKER_PORT%

IF ERRORLEVEL 1 (
    echo.
    echo =============================================================================
    echo Worker exited with error code: %ERRORLEVEL%
    echo =============================================================================
)

pause