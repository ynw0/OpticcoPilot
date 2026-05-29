#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Install OpticCopilot Zemax Worker as a Windows Service.

.DESCRIPTION
    This script installs the Zemax Worker as a Windows Service using sc.exe
    (built-in) with automatic restart on failure configuration.

    The service will:
    - Start automatically on system boot
    - Restart up to 3 times on failure (60-second delay between retries)
    - Run with current working directory set to the project root

.PARAMETER ServiceName
    Internal service name. Default: OpticCopilotZemaxWorker

.PARAMETER DisplayName
    Human-readable service name. Default: OpticCopilot Zemax Worker

.PARAMETER Host
    Host interface to bind. Default: 0.0.0.0

.PARAMETER Port
    TCP port to listen on. Default: 8001

.PARAMETER Uninstall
    If specified, uninstalls the service instead of installing.

.ENVIRONMENT VARIABLES
    OPTICCOPILOT_WORKER_HOST=0.0.0.0   - Host interface to bind
    OPTICCOPILOT_WORKER_PORT=8001      - TCP port to listen on
    OPTICCOPILOT_WORKER_TIMEOUT=120    - Request timeout in seconds
    OPTICCOPILOT_WORKER_ENABLED=true   - Whether worker is enabled
    OPTICCOPILOT_WORKER_ZEMAX_MODE=standalone  - Zemax connection mode

.EXAMPLE
    # Install with defaults
    .\install_worker_service.ps1

.EXAMPLE
    # Install with custom port
    .\install_worker_service.ps1 -Port 9000

.EXAMPLE
    # Uninstall the service
    .\install_worker_service.ps1 -Uninstall

.NOTES
    - Requires Administrator privileges (checked via #Requires)
    - Uses sc.exe (built-in Windows) as primary service installation method
    - Falls back to nssm if sc.exe fails and nssm is available in PATH
    - Assumes script is run from project root directory
    - Virtual environment should exist at .venv or venv relative to project root
#>

[CmdletBinding()]
param(
    [string]$ServiceName = "OpticCopilotZemaxWorker",
    [string]$DisplayName = "OpticCopilot Zemax Worker",
    [string]$Host = "0.0.0.0",
    [int]$Port = 8001,
    [int]$Timeout = 120,
    [switch]$Uninstall
)

# Service configuration
$ServiceConfig = @{
    ServiceName = $ServiceName
    DisplayName = $DisplayName
    Description = "OpticCopilot Zemax Worker - MCP SSE server for Zemax OpticStudio integration"
    Host = $Host
    Port = $Port
    Timeout = $Timeout
    Enabled = "true"
    ZemaxMode = "standalone"
}

# Paths
$ProjectRoot = $PSScriptRoot
if ([string]::IsNullOrEmpty($ProjectRoot)) {
    $ProjectRoot = Get-Location
}
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$VenvActivate = Join-Path $ProjectRoot ".venv\Scripts\Activate.ps1"

# Fallback paths for venv
$AltVenvPython = Join-Path $ProjectRoot "venv\Scripts\python.exe"
$AltVenvActivate = Join-Path $ProjectRoot "venv\Scripts\Activate.ps1"

# Use absolute path for the Python module launch
$PythonExe = $VenvPython
if (-not (Test-Path $PythonExe)) {
    $PythonExe = $AltVenvPython
    $VenvActivate = $AltVenvActivate
}

# Build the service executable path (using python.exe directly with module launch)
$ServiceCommand = "`"$PythonExe`" -m opticcopilot.worker.zemax_worker --host $Host --port $Port"

function Test-Administrator {
    $currentUser = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($currentUser)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Install-Service {
    Write-Host "==============================================" -ForegroundColor Cyan
    Write-Host "Installing $DisplayName" -ForegroundColor Cyan
    Write-Host "==============================================" -ForegroundColor Cyan
    Write-Host ""

    # Verify Python exists
    if (-not (Test-Path $PythonExe)) {
        Write-Error "Python not found at: $PythonExe"
        Write-Error "Please ensure the virtual environment exists at:"
        Write-Error "  - $VenvPython"
        Write-Error "  - $AltVenvPython"
        return $false
    }

    # Check if service already exists
    $existingService = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($existingService) {
        Write-Warning "Service '$ServiceName' already exists. Removing old installation..."
        Uninstall-Service
        Start-Sleep -Seconds 1
    }

    Write-Host "Service Name:     $ServiceName"
    Write-Host "Display Name:     $DisplayName"
    Write-Host "Python:           $PythonExe"
    Write-Host "Command:          $ServiceCommand"
    Write-Host ""

    # Create service using sc.exe
    Write-Host "Creating service with sc.exe..." -ForegroundColor Yellow

    # Set empty environment variables for the service
    $scCreateOutput = & sc.exe create $ServiceName binPath= "$ServiceCommand" start= auto DisplayName= "$DisplayName" > $null 2>&1
    $scResult = $LASTEXITCODE

    if ($scResult -ne 0) {
        Write-Warning "sc.exe create failed (exit code: $scResult). Trying nssm fallback..."

        # Check if nssm is available
        $nssmPath = Get-Command nssm -ErrorAction SilentlyContinue
        if ($nssmPath) {
            Write-Host "Using nssm to install service..." -ForegroundColor Yellow
            & nssm.exe install $ServiceName $PythonExe " -m opticcopilot.worker.zemax_worker --host $Host --port $Port" | Out-Null

            if ($LASTEXITCODE -eq 0) {
                Write-Host "Service installed successfully via nssm." -ForegroundColor Green
            }
            else {
                Write-Error "nssm installation also failed."
                return $false
            }
        }
        else {
            Write-Error "sc.exe failed and nssm is not available."
            Write-Error "Please install nssm from https://nssm.cc/ or run as Administrator."
            return $false
        }
    }
    else {
        Write-Host "Service created via sc.exe." -ForegroundColor Green
    }

    # Configure failure actions (restart 3 times with 60-second delay)
    Write-Host "Configuring failure actions (3 retries, 60s delay)..." -ForegroundColor Yellow
    & sc.exe failure "$ServiceName" reset= 60 actions= restart/60000/restart/60000/restart/60000 | Out-Null

    # Set description
    & sc.exe description $ServiceName "$($ServiceConfig.Description)" | Out-Null

    # Configure environment variables for the service
    # Note: Services don't inherit user environment variables, so we set them via registry
    $envRegPath = "HKLM\SYSTEM\CurrentControlSet\Services\$ServiceName\Parameters"
    if (-not (Test-Path $envRegPath)) {
        New-Item -Path $envRegPath -Force | Out-Null
    }
    New-ItemProperty -Path $envRegPath -Name "Environment" -Value @(
        "OPTICCOPILOT_WORKER_HOST=$Host",
        "OPTICCOPILOT_WORKER_PORT=$Port",
        "OPTICCOPILOT_WORKER_TIMEOUT=$Timeout",
        "OPTICCOPILOT_WORKER_ENABLED=true",
        "OPTICCOPILOT_WORKER_ZEMAX_MODE=standalone"
    ) -PropertyType MultiString -Force | Out-Null

    # Start the service
    Write-Host ""
    Write-Host "Starting service..." -ForegroundColor Yellow
    Start-Service -Name $ServiceName -ErrorAction Stop

    # Wait a moment for service to start
    Start-Sleep -Seconds 2

    # Verify service is running
    $service = Get-Service -Name $ServiceName
    if ($service.Status -eq 'Running') {
        Write-Host ""
        Write-Host "==============================================" -ForegroundColor Green
        Write-Host "Service installed and running successfully!" -ForegroundColor Green
        Write-Host "==============================================" -ForegroundColor Green
        Write-Host ""
        Write-Host "Service Name:  $ServiceName"
        Write-Host "Status:        $($service.Status)"
        Write-Host "Startup Type:  $($service.StartType)"
        Write-Host ""
        Write-Host "View logs:     Get-Content -Wait -Path C:\Windows\Logs\WindowsEventLog*.log"
        Write-Host "Stop service:  Stop-Service -Name $ServiceName"
        Write-Host "Restart:       Restart-Service -Name $ServiceName"
        return $true
    }
    else {
        Write-Warning "Service created but not running. Status: $($service.Status)"
        Write-Host "Check Windows Event Viewer for errors."
        return $false
    }
}

function Uninstall-Service {
    Write-Host "==============================================" -ForegroundColor Cyan
    Write-Host "Uninstalling $DisplayName" -ForegroundColor Cyan
    Write-Host "==============================================" -ForegroundColor Cyan
    Write-Host ""

    # Stop service if running
    $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($service) {
        if ($service.Status -eq 'Running') {
            Write-Host "Stopping service..." -ForegroundColor Yellow
            Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
        }

        Write-Host "Deleting service..." -ForegroundColor Yellow
        & sc.exe delete $ServiceName | Out-Null

        if ($LASTEXITCODE -eq 0) {
            Write-Host "Service uninstalled successfully." -ForegroundColor Green
        }
        else {
            Write-Warning "sc.exe delete failed. Service may still exist."
        }
    }
    else {
        Write-Host "Service '$ServiceName' not found." -ForegroundColor Yellow
    }

    Write-Host ""
}

# Main execution
if (-not (Test-Administrator)) {
    Write-Error "This script requires Administrator privileges."
    Write-Error "Please run PowerShell as Administrator and try again."
    exit 1
}

if ($Uninstall) {
    Uninstall-Service
}
else {
    $result = Install-Service
    exit $(if ($result) { 0 } else { 1 })
}