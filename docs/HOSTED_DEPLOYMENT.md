# CaseLens — Hosted Synthetic Demo Deployment Guide

## Runtime Separation
- **Offline desktop (`CASELENS_RUNTIME_MODE=offline`, default):** Binds to `127.0.0.1:8765`, uses local Ollama (`127.0.0.1:11434`), and **hard-blocks Groq** even if `GROQ_API_KEY` is present.
- **Hosted synthetic demo (`CASELENS_RUNTIME_MODE=hosted`):** Uses server-side **Groq** (`GROQ_API_KEY`, `GROQ_MODEL`), disables public admin endpoints (`403`) and local folder browsing (`403`), hides default credentials, excludes QA fixtures (`REAL-TEST-999`), enforces per-session rate/size limits + expiry, and isolates each visitor into their own synthetic copies of `SYN-2026-001` (₹48,000) and `SYN-2026-003` (₹18,750).

## Environment Variables (Server-Side ONLY)
Copy `.env.example` to your host's secret manager (never commit `.env`):
- `CASELENS_RUNTIME_MODE=hosted`
- `GROQ_API_KEY=<your key>` (never exposed to browser bundle, API responses, or logs)
- `GROQ_MODEL=llama-3.1-8b-instant`
- `DATABASE_URL=<private managed PostgreSQL URL>`
- `CASELENS_CORS_ORIGINS=https://<your-staging-domain>`
- `CASELENS_HOSTED_SESSION_TTL_MIN=60`
- `CASELENS_BUILD_ID=<git-sha-or-release-tag>`

## Security Checklist Before Public Sharing
1. Terminate HTTPS at your hosting platform / reverse proxy; keep PostgreSQL unexposed to the public internet.
2. Confirm `/api/health` returns `runtime_mode: "hosted"`, `build_id`, and **never** prints `GROQ_API_KEY`.
3. Verify two fresh browser sessions (including a second device/network) are isolated and `POST /api/cases/{id}/assign-folder` and `/api/admin/*` return `403`.
4. Verify Groq tool selection executes for English & Tamil questions and gracefully displays the `deterministic-fallback` label on timeout / HTTP `429` / missing key.
5. Keep the hosted demo private until all HTTPS staging checks pass.
