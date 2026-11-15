# Protocol Deviation Mining: React UI

React + Vite front end for the PrefixSpan mining code in `../src`, served through a thin FastAPI layer in `../api`.

## Run (two terminals, from the project root)

```bash
# 1. API
pip install -r requirements.txt -r requirements-api.txt
uvicorn api.main:app --reload --port 8000

# 2. UI
cd frontend
npm install
npm run dev          # http://localhost:5173
```

Vite proxies `/api/*` to port 8000. To point at a deployed API set `VITE_API_URL` in `frontend/.env`.

## Endpoints

| Route | Purpose |
| --- | --- |
| `GET /api/summary?min_support=` | KPIs, severity split, per-site deviation rate |
| `GET /api/patterns?min_support=&q=&sort=&limit=` | Deviation pathways with support, confidence, lift |
| `GET /api/risk-events?min_support=` | Event risk scores |
| `GET /api/length-distribution?min_support=` | Pathway length histogram |
| `GET /api/patients` / `GET /api/patients/{id}` | Patient list and chronological journey |
