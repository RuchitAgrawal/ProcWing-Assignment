FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ .
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY --chown=1000:1000 backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir state && chown 1000:1000 state
COPY --chown=1000:1000 backend/ backend/
COPY --chown=1000:1000 data/ data/
COPY --from=ui --chown=1000:1000 /ui/dist/ frontend/dist/
USER 1000:1000
ENV HOST=0.0.0.0 PYTHONDONTWRITEBYTECODE=1
EXPOSE 3000
CMD ["python", "backend/run.py"]
