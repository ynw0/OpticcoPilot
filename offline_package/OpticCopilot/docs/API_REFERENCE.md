# API Reference

Base URL: `http://localhost:8000`

---

## HTML Pages

These endpoints return rendered HTML pages for the web interface.

### GET /

Landing page with project overview.

**Response:** `text/html`

**Example:**

```bash
curl http://localhost:8000/
```

---

### GET /chat

AI chat interface with SSE streaming support.

**Response:** `text/html`

**Example:**

```bash
curl http://localhost:8000/chat
```

---

### GET /viewer

MTF and Spot diagram viewer using Chart.js.

**Response:** `text/html`

**Example:**

```bash
curl http://localhost:8000/viewer
```

---

### GET /projects

Project management page.

**Response:** `text/html`

**Example:**

```bash
curl http://localhost:8000/projects
```

---

### GET /report

Report generation page.

**Response:** `text/html`

**Example:**

```bash
curl http://localhost:8000/report
```

---

### GET /design

Lens design form.

**Response:** `text/html`

**Example:**

```bash
curl http://localhost:8000/design
```

---

## API Endpoints

### POST /api/chat

Send a message to the multi-agent pipeline and receive a structured response.

**Request JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "message": {
      "type": "string",
      "description": "User message to process through the agent pipeline"
    }
  },
  "required": ["message"]
}
```

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "success": { "type": "boolean" },
    "data": { "type": "object" },
    "errors": { "type": "array", "items": { "type": "string" } },
    "messages": { "type": "array", "items": { "type": "string" } },
    "latency_ms": { "type": "number" }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Design a 50mm f/1.4 lens"}'
```

**Example Response:**

```json
{
  "success": true,
  "data": {
    "planner": { "plan": [...] },
    "operator": { "results": {...} },
    "analysis": { "summary": {...} }
  },
  "errors": [],
  "messages": [],
  "latency_ms": 2450.12
}
```

---

### GET /api/chat/stream

SSE streaming endpoint for the agent pipeline. Streams real-time events for Planner, Operator, and Analysis stages.

**Query Parameters:**

| Name    | Type   | Required | Description         |
|---------|--------|----------|---------------------|
| message | string | Yes      | User message to process |

**Response:** `text/event-stream`

**Event Format:**

```
data: {"stage": "planner", "status": "started", "data": {}}

data: {"stage": "planner", "status": "completed", "data": {"plan": [...]}}

data: {"stage": "operator", "status": "started", "data": {}}

data: {"stage": "operator", "status": "completed", "data": {...}}

data: {"stage": "analysis", "status": "started", "data": {}}

data: {"stage": "analysis", "status": "completed", "data": {...}}
```

**Example:**

```bash
curl "http://localhost:8000/api/chat/stream?message=Design+a+50mm+f/1.4+lens"
```

---

### POST /api/design

Create a new lens system.

**Request JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "name": { "type": "string", "description": "System name" },
    "efl": { "type": "number", "description": "Effective focal length (mm)" },
    "f_number": { "type": "number", "description": "F-number" },
    "fov": { "type": "number", "description": "Field of view (degrees)" },
    "wavelengths": {
      "type": "array",
      "items": { "type": "number" },
      "description": "List of wavelengths in micrometers"
    },
    "fields": {
      "type": "array",
      "items": { "type": "number" },
      "description": "List of field angles in degrees"
    },
    "aperture": {
      "type": "object",
      "description": "Aperture specification"
    }
  },
  "required": ["name"]
}
```

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "data": { "type": "object" },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/design \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Cooke Triplet",
    "efl": 50,
    "f_number": 2.8,
    "fov": 20,
    "wavelengths": [0.486, 0.587, 0.656],
    "fields": [0, 10, 14]
  }'
```

**Example Response:**

```json
{
  "ok": true,
  "data": {
    "system_id": "cooke_triplet",
    "surfaces": 6,
    "efl": 50.0,
    "f_number": 2.8
  }
}
```

---

### POST /api/analyze

Run optical analysis on an existing system.

**Request JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "system_id": {
      "type": "string",
      "description": "Identifier of the lens system to analyze"
    },
    "analysis_type": {
      "type": "string",
      "description": "Analysis type: mtf, spot, or comma-separated list"
    }
  },
  "required": ["system_id"]
}
```

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "data": { "type": "object" },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "system_id": "cooke_triplet",
    "analysis_type": "mtf"
  }'
```

**Example Response:**

```json
{
  "ok": true,
  "data": {
    "mtf": {
      "tangential": [[0, 0.95], [10, 0.82], [20, 0.65]],
      "sagittal": [[0, 0.96], [10, 0.84], [20, 0.68]]
    }
  }
}
```

---

### POST /api/optimize

Run optimization on an existing lens system.

**Request JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "system_id": {
      "type": "string",
      "description": "Identifier of the lens system to optimize"
    },
    "strategy": {
      "type": "string",
      "description": "Merit function template name (default: local)"
    },
    "cycles": {
      "type": "string",
      "description": "Number of optimization cycles (default: 5)"
    }
  },
  "required": ["system_id"]
}
```

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "data": { "type": "object" },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/optimize \
  -H "Content-Type: application/json" \
  -d '{
    "system_id": "cooke_triplet",
    "strategy": "local",
    "cycles": "10"
  }'
```

**Example Response:**

```json
{
  "ok": true,
  "data": {
    "merit_value": 0.0234,
    "cycles_run": 10,
    "improved": true
  }
}
```

---

### POST /api/report

Generate an optical analysis report.

**Request JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "system_id": {
      "type": "string",
      "description": "Identifier of the lens system"
    },
    "format": {
      "type": "string",
      "enum": ["markdown", "html", "pdf"],
      "description": "Output format (default: markdown)"
    },
    "analyses": {
      "type": "object",
      "description": "Optional pre-computed analysis data"
    },
    "system_data": {
      "type": "object",
      "description": "Optional system specification data"
    }
  },
  "required": ["system_id"]
}
```

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "data": {
      "type": "object",
      "properties": {
        "report_text": { "type": "string" },
        "path": { "type": "string" },
        "format": { "type": "string" }
      }
    },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/report \
  -H "Content-Type: application/json" \
  -d '{
    "system_id": "cooke_triplet",
    "format": "html"
  }'
```

**Example Response:**

```json
{
  "ok": true,
  "data": {
    "report_text": "<html>...</html>",
    "path": "/tmp/cooke_triplet_report.html",
    "format": "html"
  }
}
```

---

### GET /api/projects

List all discovered projects.

**Response JSON Schema:**

```json
{
  "type": "array",
  "items": {
    "type": "object",
    "properties": {
      "id": { "type": "string" },
      "type": { "type": "string" },
      "modified": { "type": "string", "format": "date-time" },
      "size": { "type": "integer", "description": "File size in bytes" }
    }
  }
}
```

**Example:**

```bash
curl http://localhost:8000/api/projects
```

**Example Response:**

```json
[
  {
    "id": "cooke_triplet",
    "type": "zemax",
    "modified": "2025-05-20T14:30:00+00:00",
    "size": 45056
  },
  {
    "id": "mobile_camera",
    "type": "zemax",
    "modified": "2025-05-19T09:15:00+00:00",
    "size": 32768
  }
]
```

---

### POST /api/projects

Create a new project metadata entry.

**Request JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "name": { "type": "string", "description": "Project display name" },
    "type": {
      "type": "string",
      "default": "zemax",
      "description": "Project type"
    },
    "specs": {
      "type": "object",
      "description": "Optional design specifications"
    }
  },
  "required": ["name"]
}
```

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "project": {
      "type": "object",
      "properties": {
        "id": { "type": "string" },
        "name": { "type": "string" },
        "type": { "type": "string" },
        "specs": { "type": "object" },
        "created": { "type": "string", "format": "date-time" },
        "updated": { "type": "string", "format": "date-time" },
        "file_path": { "type": "string" },
        "modified": { "type": "string", "format": "date-time" },
        "size": { "type": "integer" }
      }
    },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/projects \
  -H "Content-Type: application/json" \
  -d '{
    "name": "New Telephoto",
    "type": "zemax",
    "specs": {"efl": 200, "f_number": 4}
  }'
```

**Example Response:**

```json
{
  "ok": true,
  "project": {
    "id": "New_Telephoto",
    "name": "New Telephoto",
    "type": "zemax",
    "specs": {"efl": 200, "f_number": 4},
    "created": "2025-05-25T10:00:00+00:00",
    "updated": "2025-05-25T10:00:00+00:00"
  }
}
```

---

### GET /api/projects/{id}

Get detailed information for a single project.

**Path Parameters:**

| Name      | Type   | Description                    |
|-----------|--------|--------------------------------|
| id        | string | Project identifier (filename stem) |

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "project": {
      "type": "object",
      "properties": {
        "id": { "type": "string" },
        "type": { "type": "string" },
        "name": { "type": "string" },
        "specs": { "type": "object" },
        "created": { "type": "string", "format": "date-time" },
        "updated": { "type": "string", "format": "date-time" },
        "modified": { "type": "string", "format": "date-time" },
        "size": { "type": "integer" },
        "file_path": { "type": "string" }
      }
    },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl http://localhost:8000/api/projects/cooke_triplet
```

**Example Response:**

```json
{
  "ok": true,
  "project": {
    "id": "cooke_triplet",
    "type": "zemax",
    "name": "cooke_triplet",
    "specs": {},
    "created": null,
    "updated": null,
    "modified": "2025-05-20T14:30:00+00:00",
    "size": 45056,
    "file_path": "data/outputs/cooke_triplet.zmx"
  }
}
```

---

### DELETE /api/projects/{id}

Delete a project's metadata entry. The associated .zmx file is not removed from disk.

**Path Parameters:**

| Name      | Type   | Description         |
|-----------|--------|---------------------|
| id        | string | Project identifier  |

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "deleted": { "type": "string" },
    "error": {
      "type": "object",
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    }
  }
}
```

**Example:**

```bash
curl -X DELETE http://localhost:8000/api/projects/New_Telephoto
```

**Example Response:**

```json
{
  "ok": true,
  "deleted": "New_Telephoto"
}
```

---

### GET /api/outputs

List generated report files from the outputs directory.

**Response JSON Schema:**

```json
{
  "type": "array",
  "items": {
    "type": "object",
    "properties": {
      "filename": { "type": "string" },
      "size": { "type": "integer", "description": "File size in bytes" },
      "modified": { "type": "string", "format": "date-time" }
    }
  }
}
```

**Example:**

```bash
curl http://localhost:8000/api/outputs
```

**Example Response:**

```json
[
  {
    "filename": "cooke_triplet_report.html",
    "size": 12480,
    "modified": "2025-05-25T10:30:00"
  },
  {
    "filename": "analysis_20250525_103000.md",
    "size": 4096,
    "modified": "2025-05-25T10:30:00"
  }
]
```

---

### POST /api/upload

Upload a .zmx file. The file is saved to the outputs directory with a timestamp prefix.

**Request:** `multipart/form-data`

| Name | Type   | Required | Description                        |
|------|--------|----------|------------------------------------|
| file | binary | Yes      | .zmx file (max 50MB)               |

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "ok": { "type": "boolean" },
    "filename": { "type": "string" },
    "size": { "type": "integer", "description": "File size in bytes" }
  }
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/api/upload \
  -F "file=@/path/to/design.zmx"
```

**Example Response:**

```json
{
  "ok": true,
  "filename": "20250525_103000_design.zmx",
  "size": 45056
}
```

---

### GET /health

Health check endpoint.

**Response JSON Schema:**

```json
{
  "type": "object",
  "properties": {
    "status": { "type": "string", "enum": ["ok", "error"] },
    "version": { "type": "string" },
    "timestamp": { "type": "string", "format": "date-time" }
  }
}
```

**Example:**

```bash
curl http://localhost:8000/health
```

**Example Response:**

```json
{
  "status": "ok",
  "version": "0.3.0",
  "timestamp": "2025-05-25T10:00:00Z"
}
```
