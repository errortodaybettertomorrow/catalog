# AI Catalog Editor

React frontend plus a Python backend API for editing, reviewing, approving, versioning, and exporting catalogs.
The backend includes an OpenAI-backed operation layer that turns edit prompts into structured catalog operations before generating a versioned draft.
PDF export is rendered from structured catalog data and generic layout rules, so text, sections, page breaks, and product image areas reflow instead of editing fixed PDF coordinates.

## Structure

```text
backend/   Python API server
frontend/  React + Vite catalog editor UI
```

The old Streamlit UI has been removed. The React app is the primary UI.

## Environment

Configure these values in `.env` or in your shell:

| Variable | Purpose |
| --- | --- |
| `CATALOG_BACKEND_HOST` | Host/interface for the Python API server |
| `CATALOG_BACKEND_PORT` | Port for the Python API server |
| `CATALOG_API_PREFIX` | API route prefix, defaults to `/api` |
| `CATALOG_STORE_PATH` | Optional JSON store path; defaults under the project directory |
| `CATALOG_ASSET_STORE_PATH` | Storage path for uploaded image assets |
| `CATALOG_ASSET_BASE_URL` | Optional public base URL for stored assets |
| `CATALOG_CORS_ORIGINS` | Optional comma-separated allowed browser origins |
| `CATALOG_API_TOKEN` | Optional bearer token required by the backend |
| `OPENAI_API_KEY` | Server-side OpenAI API key for the AI layer |
| `OPENAI_API_BASE_URL` | Server-side OpenAI API base URL |
| `OPENAI_MODEL_MAIN` | Main AI model for prompt parsing and edit planning |
| `OPENAI_MODEL_OCR` | Vision-capable model for scanned PDF OCR |
| `OPENAI_API_TIMEOUT_SECONDS` | Timeout for OpenAI planner calls |
| `OPENAI_OCR_MAX_PAGES` | Maximum scanned PDF pages to OCR per upload |
| `OPENAI_OCR_RENDER_DPI` | Render DPI for scanned PDF OCR page images |
| `VITE_CATALOG_API_BASE_URL` | React API base URL, usually `/api` when using a dev proxy |
| `VITE_CATALOG_API_TOKEN` | Optional browser-side bearer token; do not use for production secrets |
| `VITE_DEV_API_TARGET` | Optional Vite dev proxy target for `/api` |

For the requested model, set:

```env
OPENAI_API_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL_MAIN=gpt-4o-mini
OPENAI_MODEL_OCR=
OPENAI_API_TIMEOUT_SECONDS=30
OPENAI_OCR_MAX_PAGES=3
OPENAI_OCR_RENDER_DPI=150
```

Keep `OPENAI_API_KEY` only on the backend. Do not expose it through any `VITE_` variable.
For OCR, use a vision-capable model. OpenAI's current image-input docs show `gpt-5.5` for vision examples; use that for best production OCR accuracy, or a cheaper vision-capable model available in your account if cost is the priority.

## Run Backend

Set `CATALOG_BACKEND_HOST` and `CATALOG_BACKEND_PORT`, then run:

```powershell
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe -m backend.server
```

Backend Python dependencies are listed in `requirements.txt`:

| Package | Purpose |
| --- | --- |
| `openai` | OpenAI Responses API planner |
| `reportlab` | Structured PDF generation |
| `pypdf` | PDF inspection/extraction checks |
| `pdfplumber` | PDF text/layout validation checks |
| `PyMuPDF` | PDF page rendering for visual QA |

The backend provides:

```text
GET  /api/health
GET  /api/catalog/{catalog_id}
GET  /api/catalog/{catalog_id}/versions
POST /api/catalog/update
POST /api/catalog/approve
POST /api/catalog/export-pdf
```

The update endpoint returns the original response fields plus:

| Field | Description |
| --- | --- |
| `operations` | Structured operations inferred from the prompt |
| `planned_changes` | Human-readable operation summary |
| `ai_metadata` | Planner/model/attachment metadata |
| `structured_catalog` | Editable catalog model used to render the preview |
| `layout_preview` | Template layout plan with page, block, image-fit, and warning metadata |

Prompt planning calls the OpenAI Responses API through the official Python SDK when `OPENAI_API_KEY`, `OPENAI_API_BASE_URL`, and `OPENAI_MODEL_MAIN` are configured. If the model call is unavailable or returns no valid operations, the backend falls back to deterministic rules and records the fallback reason in `ai_metadata`.
Scanned PDF OCR is used only when normal PDF text extraction fails and `OPENAI_MODEL_OCR` is configured.
Uploaded image assets are stored under `CATALOG_ASSET_STORE_PATH` and referenced by storage metadata; production deployments should back this path with durable storage.

The reference catalog PDF is treated as design guidance only. Do not hardcode its exact text, images, coordinates, or file name into production logic. Use template rules and structured catalog data instead.

## Run React Frontend

Install frontend dependencies and start Vite:

```powershell
cd frontend
npm install
npm run dev
```

For local development with Vite proxying API calls, set:

```powershell
$env:VITE_CATALOG_API_BASE_URL = "/api"
$env:VITE_DEV_API_TARGET = "<backend-origin>"
```

## API Notes

`POST /api/catalog/update` accepts multipart form data:

| Field | Description |
| --- | --- |
| `prompt` | Required edit request |
| `catalog_id` | Optional existing catalog ID |
| `existing_catalog` | Optional pasted/source catalog text |
| `attachments` | Optional uploaded files |

`POST /api/catalog/approve` accepts JSON:

```json
{
  "catalog_id": "catalog id",
  "version_id": "version id",
  "updated_catalog": "approved catalog content"
}
```

`POST /api/catalog/export-pdf` accepts the same JSON shape and returns `application/pdf`.
