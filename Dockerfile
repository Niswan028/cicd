# Multi-stage Dockerfile for CaseLens Hosted Synthetic Demo
# Serves FastAPI + built React UI under one HTTPS origin behind Railway proxy.
FROM node:20-slim AS ui-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CASELENS_RUNTIME_MODE=hosted \
    CASELENS_DEMO_MODE=true \
    CASELENS_API_HOST=0.0.0.0 \
    CASELENS_API_PORT=8765

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*
COPY requirements.hosted.txt /app/requirements.hosted.txt
RUN pip install --no-cache-dir -r /app/requirements.hosted.txt

COPY backend/ /app/backend/
COPY demo_data/ /app/demo_data/
COPY --from=ui-build /app/frontend/dist /app/frontend/dist

EXPOSE 8765
CMD ["sh", "-c", "python -m uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8765}"]
