# Plan: Rewrite viewer.html — Optical System Analysis Page

## Summary

Rewrite `src/opticcopilot/web/templates/viewer.html` to replace the project-selector-based workflow with a file-upload workflow, reduce tabs from 4 to 3 (MTF 曲线, 点列图, 系统信息), and eliminate all simulated/placeholder data. Also update the upload endpoint in `server.py` to accept `.zos` files alongside `.zmx`.

---

## Files to Modify

| # | File | Change |
|---|------|--------|
| 1 | `src/opticcopilot/web/templates/viewer.html` | **Complete rewrite** |
| 2 | `src/opticcopilot/api/server.py` | Update upload endpoint to accept `.zos` |

---

## Step 1: Update upload endpoint in server.py

**File**: `src/opticcopilot/api/server.py`, line 129

**Current**:
```python
if not file.filename or not file.filename.lower().endswith(".zmx"):
    raise HTTPException(status_code=400, detail="Only .zmx files are allowed")
```

**Change to**:
```python
if not file.filename or not (file.filename.lower().endswith(".zmx") or file.filename.lower().endswith(".zos")):
    raise HTTPException(status_code=400, detail="Only .zmx and .zos files are allowed")
```

**Rationale**: Requirements specify `.zmx` and `.zos` file acceptance.

---

## Step 2: Rewrite viewer.html — Complete Replacement

### Architecture

The new viewer.html uses Alpine.js (already loaded via base.html) and Chart.js (already loaded via `/static/vendor/chart.js`). It extends `base.html` and uses the existing CSS design tokens from `style.css`.

### State Model (Alpine.js `x-data`)

```javascript
{
  // File selection state
  selectedFile: null,        // File object from input
  fileName: '',              // Display name of selected file
  uploadedFileName: '',     // Server-side filename after upload
  
  // Analysis state
  analysisType: 'mtf',       // 'mtf' | 'spot' | 'info'
  loading: false,
  error: null,
  
  // Chart data (null until analysis completes)
  chartData: { mtf: null, spot: null },
  mtfChart: null,            // Chart.js instance
  spotChart: null,            // Chart.js instance
  
  // System info from API
  systemInfo: {
    filename: '—',
    focal_length: '—',
    f_number: '—',
    wavelength: '—',
    surfaces: '—',
  },
  
  // Upload state
  uploading: false,
}
```

### Flow

1. **Initial state**: Show empty state with prompt "选择 .zmx 或 .zos 文件进行分析"
2. **File selected**: Show filename + "开始分析" button
3. **Click "开始分析"**:
   - Set `uploading = true`
   - POST `/api/upload` with FormData containing the file
   - On success: store `uploadedFileName` from response
   - Set `loading = true`
   - POST `/api/analyze` with `{ system_id: uploadedFileName, analysis_type: "mtf,spot" }`
   - On success: populate `chartData`, `systemInfo`, render charts
   - On error: show error banner
4. **Tab switching**: Show/hide tab content, render charts on first visibility

### HTML Structure

```
viewer-page (x-data="viewerApp()")
├── error-banner (x-show="error")
├── viewer-header
│   └── "分析查看" title
├── file-upload-section
│   ├── hidden <input type="file" accept=".zmx,.zos" id="zmx-file-input">
│   ├── "选择光学系统文件" button → triggers file input click
│   ├── filename display (x-show="fileName")
│   └── "开始分析" button (x-show="fileName && !loading")
├── viewer-tabs (x-show="uploadedFileName")
│   ├── "MTF 曲线" tab-btn
│   ├── "点列图" tab-btn
│   └── "系统信息" tab-btn
├── tab-content panels (x-show="uploadedFileName")
│   ├── MTF panel → chart-card with canvas
│   ├── Spot panel → chart-card with canvas
│   └── Info panel → params-panel with system metadata
└── empty-state (x-show="!uploadedFileName && !loading")
```

### Removed Elements

- System `<select>` dropdown and `fetchSystems()` — replaced by file upload
- "场曲图" tab and `renderFieldCurv()` — removed (simulated data)
- "波前图" tab and `renderWavefront()` — removed (simulated data)
- Optimize section (entire section + `runOptimize()`) — out of scope
- Quality indicator (Strehl-based grade) — removed
- All placeholder/fallback data in `params` — replaced with "—" defaults
- `renderFieldCurv()` hardcoded arrays — removed
- `renderWavefront()` hardcoded arrays — removed
- `params` fallback block (lines 963-972) — removed

### Chart Rendering

**MTF Chart** — Same logic as current `renderMTF()` but:
- Only renders when `chartData.mtf` is not null
- Uses real data from API response
- X-axis label: "空间频率 (lp/mm)"
- Y-axis label: "MTF"
- All labels in Chinese

**Spot Diagram** — Same logic as current `renderSpot()` but:
- Only renders when `chartData.spot` is not null
- Uses real data from API response
- X-axis label: "X (μm)"
- Y-axis label: "Y (μm)"

**System Info Tab** — New tab replacing field curvature/wavefront:
- 文件名: `systemInfo.filename`
- 焦距: `systemInfo.focal_length`
- F数: `systemInfo.f_number`
- 波长: `systemInfo.wavelength`
- 面数: `systemInfo.surfaces`
- All values default to "—" until API provides data

### API Integration

**Upload**:
```javascript
const formData = new FormData();
formData.append('file', this.selectedFile);
const uploadRes = await fetch('/api/upload', { method: 'POST', body: formData });
const uploadData = await uploadRes.json();
this.uploadedFileName = uploadData.filename;
```

**Analyze**:
```javascript
const analyzeRes = await fetch('/api/analyze', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    system_id: this.uploadedFileName,
    analysis_type: 'mtf,spot',
  }),
});
const payload = await analyzeRes.json();
// Extract results and params from payload.data
```

### Styling

- Keep all existing CSS design tokens (`--accent-laser`, `--surface-glass`, etc.)
- Keep glass panel aesthetic (`.chart-card`, `.params-panel`)
- Keep dark theme as default
- Add file upload button styling consistent with existing `.btn-primary`
- Add filename display styling
- All text in Chinese
- Remove optimize-section CSS (no longer needed)
- Remove quality-indicator CSS (no longer needed)

### Key Design Decisions

1. **File upload before analysis**: The upload happens first, then analysis uses the server-side filename as `system_id`. This matches the existing `/api/upload` → `/api/analyze` flow.

2. **No project list**: The old `<select>` dropdown fetching from `/api/projects` is removed. The new workflow is: upload file → analyze. Simpler and more direct.

3. **System info from analyze response**: The `params` field in the analyze response contains `focal_length`, `f_number`, `wavelength`, etc. The `surfaces` count may not be in the current API response — if not present, it shows "—".

4. **Three tabs only**: MTF 曲线, 点列图, 系统信息. No field curvature, no wavefront, no optimization.

5. **Empty state**: Before file selection, show a clean prompt. No charts, no parameters, no data.

---

## Verification Plan

1. **LSP diagnostics** on `viewer.html` — N/A (Jinja2 template, not checked by LSP)
2. **LSP diagnostics** on `server.py` — Zero errors after the upload endpoint change
3. **Manual review** of template syntax — Ensure all Alpine.js directives, Jinja2 blocks, and Chart.js calls are correct
4. **Consistency check** — Verify all CSS classes used in the new template exist in `style.css` or are defined inline
5. **API contract check** — Verify the upload and analyze request/response formats match the backend implementations

---

## Risk Assessment

| Risk | Mitigation |
|------|-----------|
| Upload endpoint only accepts `.zmx` | Step 1 fixes this to also accept `.zos` |
| `system_id` for analyze may need file path, not just filename | The upload response returns `filename` (timestamped name). The analyze endpoint passes this as `system_id`. Need to verify this works end-to-end. |
| `params` in analyze response may not include `surfaces` | Show "—" if not present. Can be enhanced later. |
| Chart.js canvas rendering timing | Use `$nextTick()` after data assignment, same pattern as current code |