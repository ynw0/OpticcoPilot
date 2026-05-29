# Phase 5 Deployment Guide: Docker + Windows Worker

This guide covers deploying the OpticCopilot web API inside Docker while running the Zemax Worker natively on Windows. The Docker container hosts the FastAPI web server and MCP endpoints. The Windows Worker connects to Zemax OpticStudio via ZOS-API and exposes an SSE server that the Docker container reaches over the network.

---

## 1. Prerequisites

Before starting, verify that your environment meets the following requirements.

### 1.1 Docker Host (Linux, macOS, or Windows with WSL2)

| Requirement | Minimum Version | Notes |
|-------------|----------------|-------|
| Docker Engine | 24.0+ | `docker --version` |
| Docker Compose | 2.20+ | `docker compose version` |
| RAM | 8 GB | 4 GB for container, 4 GB for host OS |
| Disk | 10 GB free | Image layers + Chroma vector store + snapshots |

Verify Docker installation:

```bash
docker --version
# Expected output: Docker version 24.x.x or higher

docker compose version
# Expected output: Docker Compose version v2.x.x or higher
```

### 1.2 Windows Worker Host

| Requirement | Minimum Version | Notes |
|-------------|----------------|-------|
| Windows | 10 (1903+) or 11 | 64-bit, Pro or Enterprise recommended |
| ANSYS Zemax OpticStudio | 2024 R2 | Must be installed and licensed |
| Python | 3.11 | 64-bit Windows build |
| PowerShell | 5.1+ | For service installation script |

Verify Zemax installation:

```powershell
# In PowerShell
Get-ItemProperty "HKLM:\SOFTWARE\Zemax\OpticStudio" -Name "InstallPath" -ErrorAction SilentlyContinue
# Expected: InstallPath points to your OpticStudio directory
```

Verify Python installation:

```powershell
python --version
# Expected output: Python 3.11.x
```

### 1.3 Network Requirements

- The Docker host must be able to reach the Windows host on TCP port 8001.
- The Windows host must allow inbound connections on port 8001 through Windows Firewall.
- Both machines should be on the same local network if they are separate physical hosts.

---

## 2. Docker Build and Run

This section covers building the OpticCopilot Docker image and starting the container.

### 2.1 Clone the Repository

```bash
git clone <repository-url>
cd opticcopilot
```

### 2.2 Create Data Directories

The container expects persistent volumes for the Chroma vector store and optical system snapshots.

```bash
mkdir -p data/chroma data/snapshots
```

### 2.3 Configure Environment Variables

Create a `.env` file in the project root. All variables are optional; defaults are shown in parentheses.

```bash
# LLM Provider Settings
OPTICCOPILOT_LLM__PROVIDER=openai
OPTICCOPILOT_LLM__MODEL=gpt-4o
OPTICCOPILOT_LLM__API_KEY=sk-your-key-here
OPTICCOPILOT_LLM__API_BASE=
OPTICCOPILOT_LLM__TEMPERATURE=0.1
OPTICCOPILOT_LLM__MAX_TOKENS=4096
OPTICCOPILOT_LLM__TIMEOUT=60
OPTICCOPILOT_LLM__TEST_MODEL=gpt-4o-mini

# Knowledge Base Settings
OPTICCOPILOT_KNOWLEDGE__EMBEDDING_MODEL=ONNXMiniLM_L6_V2
OPTICCOPILOT_KNOWLEDGE__CHUNK_SIZE=800
OPTICCOPILOT_KNOWLEDGE__CHUNK_OVERLAP=160

# Web Server Settings
OPTICCOPILOT_WEB__HOST=0.0.0.0
OPTICCOPILOT_WEB__PORT=8000

# Agent Settings
OPTICCOPILOT_AGENTS__PLANNER_STRATEGY=sequential
OPTICCOPILOT_AGENTS__MAX_RETRIES=3
OPTICCOPILOT_AGENTS__TIMEOUT_SECONDS=60

# MCP Server Settings
OPTICCOPILOT_MCP__NAME=opticcopilot
OPTICCOPILOT_MCP__VERSION=0.1.0
OPTICCOPILOT_MCP__TRANSPORT=stdio
OPTICCOPILOT_MCP__LOG_LEVEL=info

# Worker Connection Settings
OPTICCOPILOT_WORKER__HOST=host.docker.internal
OPTICCOPILOT_WORKER__PORT=8001
OPTICCOPILOT_WORKER__URL=http://host.docker.internal:8001
OPTICCOPILOT_WORKER__TIMEOUT=120
OPTICCOPILOT_WORKER__RETRY_COUNT=3
OPTICCOPILOT_WORKER__ENABLED=true
```

### 2.4 Build the Docker Image

The Dockerfile uses a multi-stage build to keep the final image small.

```bash
docker compose build
```

Expected output (truncated):

```
[+] Building 45.2s (18/18) FINISHED
 => [builder 1/6] FROM docker.io/library/python:3.11-slim
 => [builder 2/6] RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl
 => [builder 3/6] WORKDIR /build
 => [builder 4/6] COPY pyproject.toml README.md ./
 => [builder 5/6] COPY src/ ./src/
 => [builder 6/6] RUN pip install ".[dev,knowledge,web,llm]"
 => [runtime 1/7] FROM docker.io/library/python:3.11-slim
 => [runtime 2/7] RUN apt-get update && apt-get install -y --no-install-recommends curl
 => [runtime 3/7] RUN groupadd --gid 1000 appgroup && useradd --uid 1000 --gid appgroup --shell /bin/bash --create-home appuser
 => [runtime 4/7] WORKDIR /app
 => [runtime 5/7] COPY --from=builder /wheel/*.whl ./
 => [runtime 6/7] RUN pip install --no-cache-dir *.whl && rm *.whl
 => [runtime 7/7] RUN mkdir -p /app/data/chroma /app/data/snapshots && chown -R appuser:appgroup /app
 => exporting to image
```

### 2.5 Start the Container

```bash
docker compose up -d
```

Expected output:

```
[+] Running 3/3
 ✔ Network opticcopilot-opticcopilot-net  Created
 ✔ Container opticcopilot                   Started
```

### 2.6 Verify the Container is Running

Check container status:

```bash
docker compose ps
```

Expected output:

```
NAME            IMAGE                  COMMAND                  SERVICE         CREATED          STATUS                    PORTS
opticcopilot    opticcopilot-opticcopilot   "uvicorn opticcopilot.api:app --host 0.0.0.0 --port 8000"   opticcopilot   10 seconds ago   Up 8 seconds (healthy)   0.0.0.0:8000->8000/tcp
```

Test the web API:

```bash
curl -s http://localhost:8000/
```

Expected output:

```json
{"status":"ok"}
```

### 2.7 View Logs

```bash
docker compose logs -f opticcopilot
```

### 2.8 Stop the Container

```bash
docker compose down
```

Expected output:

```
[+] Running 2/2
 ✔ Container opticcopilot  Removed
 ✔ Network opticcopilot-opticcopilot-net  Removed
```

To stop and remove volumes (this deletes the Chroma store and snapshots):

```bash
docker compose down -v
```

---

## 3. Worker Setup on Windows

The Zemax Worker must run on a Windows host with Zemax OpticStudio installed. It cannot run inside Docker because ZOS-API requires the Windows COM subsystem.

### 3.1 Prepare the Python Environment

Open PowerShell and navigate to the project root:

```powershell
cd C:\path\to\opticcopilot
```

Create a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -e ".[web]"
```

### 3.2 Manual Startup

For development or testing, run the Worker manually using the provided batch script.

```batch
scripts\start_worker.bat
```

The script sets the following environment variables automatically:

| Variable | Default Value | Description |
|----------|--------------|-------------|
| `OPTICCOPILOT_WORKER_HOST` | `0.0.0.0` | Interface to bind |
| `OPTICCOPILOT_WORKER_PORT` | `8001` | TCP port to listen on |
| `OPTICCOPILOT_WORKER_TIMEOUT` | `120` | Request timeout in seconds |
| `OPTICCOPILOT_WORKER_ENABLED` | `true` | Whether the Worker is enabled |
| `OPTICCOPILOT_WORKER_ZEMAX_MODE` | `standalone` | Zemax connection mode |

Expected console output:

```
=============================================================================
OpticCopilot Zemax Worker
=============================================================================
Host:      0.0.0.0
Port:      8001
Timeout:   120
Enabled:   true
ZemaxMode: standalone
=============================================================================

Activating virtual environment: .venv\Scripts\activate.bat

Starting Zemax Worker...
Command: python -m opticcopilot.worker.zemax_worker --host 0.0.0.0 --port 8001

Press Ctrl+C to stop the worker.
=============================================================================
INFO:     Started server process [12345]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://0.0.0.0:8001 (Press CTRL+C to quit)
```

To stop the Worker, press `Ctrl+C` in the console window.

### 3.3 Install as a Windows Service

For production deployments, install the Worker as a Windows Service so it starts automatically on boot.

**Step 1: Open PowerShell as Administrator**

Right-click the Start button, select "Windows PowerShell (Admin)" or "Terminal (Admin)".

**Step 2: Navigate to the project root**

```powershell
cd C:\path\to\opticcopilot
```

**Step 3: Run the installation script**

```powershell
.\scripts\install_worker_service.ps1
```

Expected output:

```
==============================================
Installing OpticCopilot Zemax Worker
==============================================

Service Name:     OpticCopilotZemaxWorker
Display Name:     OpticCopilot Zemax Worker
Python:           C:\path\to\opticcopilot\.venv\Scripts\python.exe
Command:          "C:\path\to\opticcopilot\.venv\Scripts\python.exe" -m opticcopilot.worker.zemax_worker --host 0.0.0.0 --port 8001

Creating service with sc.exe...
Service created via sc.exe.
Configuring failure actions (3 retries, 60s delay)...

Starting service...

==============================================
Service installed and running successfully!
==============================================

Service Name:  OpticCopilotZemaxWorker
Status:        Running
Startup Type:  Automatic

View logs:     Get-Content -Wait -Path C:\Windows\Logs\WindowsEventLog*.log
Stop service:  Stop-Service -Name OpticCopilotZemaxWorker
Restart:       Restart-Service -Name OpticCopilotZemaxWorker
```

**Step 4: Verify the service is running**

```powershell
Get-Service -Name OpticCopilotZemaxWorker
```

Expected output:

```
Status   Name               DisplayName
------   ----               -----------
Running  OpticCopilotZem... OpticCopilot Zemax Worker
```

#### Service Installation Parameters

You can customize the installation with these parameters:

```powershell
# Install with custom port
.\scripts\install_worker_service.ps1 -Port 9000

# Install with custom service name
.\scripts\install_worker_service.ps1 -ServiceName "MyZemaxWorker" -DisplayName "My Zemax Worker"

# Uninstall the service
.\scripts\install_worker_service.ps1 -Uninstall
```

| Parameter | Default | Description |
|-----------|---------|-------------|
| `-ServiceName` | `OpticCopilotZemaxWorker` | Internal Windows service name |
| `-DisplayName` | `OpticCopilot Zemax Worker` | Human-readable service name |
| `-Host` | `0.0.0.0` | Interface to bind |
| `-Port` | `8001` | TCP port to listen on |
| `-Timeout` | `120` | Request timeout in seconds |
| `-Uninstall` | N/A | Remove the service instead of installing |

### 3.4 Verify Worker Health

From any machine that can reach the Windows host:

```bash
curl http://<windows-host-ip>:8001/health
```

Expected output when Zemax is connected:

```json
{"status":"ok","zemax_connected":true}
```

Expected output when Zemax is not available:

```json
{"status":"ok","zemax_connected":false}
```

---

## 4. Network Configuration

The Docker container must reach the Windows Worker over the network. The correct configuration depends on your Docker setup.

### 4.1 Docker Desktop on Windows or macOS

Docker Desktop supports the special DNS name `host.docker.internal` which resolves to the host machine. The `docker-compose.yml` already defaults to this, and `extra_hosts` is configured automatically by Docker Desktop.

No additional configuration is needed if the Worker is running on the same machine as Docker Desktop.

### 4.2 Native Linux Docker

Linux Docker does **not** support `host.docker.internal` by default. The `docker-compose.yml` includes `extra_hosts` mapping `host.docker.internal` to `host-gateway`, but you must set the Worker URL explicitly:

```bash
export OPTICCOPILOT_WORKER__URL=http://172.17.0.1:8001
docker compose up -d
```

The default bridge IP `172.17.0.1` may vary. Verify with:

```bash
ip addr show docker0 | grep inet
```

### 4.3 Separate Windows Worker Machine

If the Worker runs on a different machine than the Docker host, set the Windows Worker's IP address:

```bash
export OPTICCOPILOT_WORKER__URL=http://192.168.1.100:8001
docker compose up -d
```

Replace `192.168.1.100` with your Windows Worker's actual IP address.

### 4.3 Windows Firewall Rules

The Windows host must allow inbound TCP connections on port 8001.

**Add firewall rule via PowerShell (Admin):**

```powershell
New-NetFirewallRule -DisplayName "OpticCopilot Zemax Worker" `
    -Direction Inbound `
    -Protocol TCP `
    -LocalPort 8001 `
    -Action Allow `
    -Profile Domain,Private,Public
```

**Verify the rule:**

```powershell
Get-NetFirewallRule -DisplayName "OpticCopilot Zemax Worker"
```

**Remove the rule:**

```powershell
Remove-NetFirewallRule -DisplayName "OpticCopilot Zemax Worker"
```

### 4.4 Environment Variable Reference

These variables control how the Docker container connects to the Worker:

| Variable | Default | Description |
|----------|---------|-------------|
| `OPTICCOPILOT_WORKER__HOST` | `host.docker.internal` | Worker host address (Docker Desktop) or IP address (Linux) |
| `OPTICCOPILOT_WORKER__PORT` | `8001` | Worker SSE server port |
| `OPTICCOPILOT_WORKER__URL` | `http://host.docker.internal:8001` | Full Worker URL (scheme://host:port) |
| `OPTICCOPILOT_WORKER__TIMEOUT` | `120` | Request timeout in seconds |
| `OPTICCOPILOT_WORKER__RETRY_COUNT` | `3` | Connection retry attempts |
| `OPTICCOPILOT_WORKER__ENABLED` | `true` | Whether to use the remote Worker |

---

## 5. Troubleshooting

### 5.1 Docker Build Fails

**Symptom:** `docker compose build` exits with an error.

**Check the Docker daemon:**

```bash
docker info
```

If this fails, start Docker:

```bash
# Linux
sudo systemctl start docker

# macOS
open -a Docker
```

**Check disk space:**

```bash
df -h
```

The build requires at least 5 GB of free space for image layers. Clean up old images if needed:

```bash
docker system prune -a
```

**Check network connectivity during build:**

The build downloads Python packages from PyPI. Verify internet access:

```bash
curl -I https://pypi.org
```

**Check build logs for specific errors:**

```bash
docker compose build --no-cache --progress=plain 2>&1 | tee build.log
```

### 5.2 Worker Not Reachable

**Symptom:** `curl http://<host>:8001/health` times out or returns connection refused.

**Check the Worker is running:**

On Windows PowerShell:

```powershell
Get-Process -Name python -ErrorAction SilentlyContinue | Select-Object Id, ProcessName
```

If using the service:

```powershell
Get-Service -Name OpticCopilotZemaxWorker
```

**Check Windows Firewall:**

```powershell
Test-NetConnection -ComputerName localhost -Port 8001
```

If this fails, add the firewall rule (see Section 4.3).

**Check Worker logs:**

For manual startup, check the console window. For the service, check Windows Event Viewer:

```powershell
Get-WinEvent -FilterHashtable @{LogName='Application'; ID=0} -MaxEvents 20
```

**Check network path from Docker:**

Exec into the container and test connectivity:

```bash
docker exec -it opticcopilot bash
```

Inside the container:

```bash
# For Docker Desktop
ping host.docker.internal

# For Linux with host IP
curl -v http://192.168.1.100:8001/health
```

**Verify environment variables:**

```bash
docker exec opticcopilot env | grep OPTICCOPILOT_WORKER
```

Expected output:

```
OPTICCOPILOT_WORKER__HOST=host.docker.internal
OPTICCOPILOT_WORKER__PORT=8001
```

### 5.3 Zemax Tools Fail

**Symptom:** Tool calls return errors about Zemax connection or license.

**Check Zemax license:**

Open Zemax OpticStudio and verify the license is active. The Worker connects in `standalone` mode by default, which requires a valid license.

**Check ZOS-API mode:**

The Worker supports these modes via `--zemax-mode`:

| Mode | Description |
|------|-------------|
| `standalone` | Opens a new OpticStudio instance (default) |
| `interactive` | Connects to an already running instance |

To change the mode for manual startup:

```batch
set OPTICCOPILOT_WORKER_ZEMAX_MODE=interactive
scripts\start_worker.bat
```

To change the mode for the service, uninstall and reinstall with the appropriate environment variable.

**Check Zemax logs:**

Zemax OpticStudio logs are typically found in:

```
C:\Users\<username>\Documents\Zemax\Logs\
```

### 5.4 SSE Connection Timeout

**Symptom:** API requests that use Zemax tools hang and eventually return a timeout error.

**Check Worker port accessibility:**

```bash
curl -v --max-time 5 http://<worker-host>:8001/health
```

If this hangs, the Worker is not responding. Restart it.

**Increase timeout:**

Set a longer timeout in `.env`:

```bash
OPTICCOPILOT_WORKER__TIMEOUT=300
```

Then restart the container:

```bash
docker compose down
docker compose up -d
```

**Check for network latency:**

If the Docker host and Windows Worker are on different machines, high latency can cause timeouts. Place them on the same local network or increase the retry count:

```bash
OPTICCOPILOT_WORKER__RETRY_COUNT=5
```

### 5.5 Queue Backlog

**Symptom:** Requests queue up and response times increase.

**Check Worker CPU usage:**

On Windows, open Task Manager and check Python CPU usage. Zemax operations are CPU-intensive. If the Worker is at 100% CPU, consider:

- Running the Worker on a machine with more CPU cores.
- Reducing concurrent requests to the API.

**Check the queue depth:**

The Worker uses a `RequestQueue` with `max_concurrent=1` to prevent ZOS-API race conditions. Only one Zemax operation runs at a time. If you see backlog, this is expected behavior. The container health check uses `|| true` for the Worker check so the container stays healthy even when the Worker is busy.

**Increase timeout for long operations:**

Some Zemax analyses (e.g., full system optimization) can take minutes. Increase the timeout:

```bash
OPTICCOPILOT_WORKER__TIMEOUT=600
```

**Restart the Worker:**

If the queue appears stuck, restart the service:

```powershell
Restart-Service -Name OpticCopilotZemaxWorker
```

Or for manual startup, stop with `Ctrl+C` and rerun `start_worker.bat`.

---

## Quick Reference

### Start Everything

```bash
# Terminal 1: Docker host
docker compose up -d
curl http://localhost:8000/

# Terminal 2: Windows PowerShell (Admin)
cd C:\path\to\opticcopilot
.\scripts\install_worker_service.ps1
```

### Stop Everything

```bash
# Docker host
docker compose down
```

```powershell
# Windows PowerShell (Admin)
.\scripts\install_worker_service.ps1 -Uninstall
```

### Restart Worker Only

```powershell
Restart-Service -Name OpticCopilotZemaxWorker
```

### View All Logs

```bash
# Docker container
docker compose logs -f opticcopilot
```

```powershell
# Windows service
Get-WinEvent -FilterHashtable @{LogName='Application'} -MaxEvents 50 | Format-Table TimeCreated, Message -Wrap
```
