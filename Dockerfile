FROM node:24-slim AS web
WORKDIR /src
COPY package*.json ./
COPY apps/web/package.json apps/web/package.json
RUN npm ci
COPY apps/web apps/web
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY apps/api/requirements.lock apps/api/requirements.lock
RUN pip install --no-cache-dir -r apps/api/requirements.lock
COPY apps/api apps/api
COPY --from=web /src/apps/web/dist apps/web/dist
RUN useradd --create-home docupilot && mkdir /app/data && chown docupilot /app/data
USER docupilot
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready',timeout=4)"
CMD ["python","-m","uvicorn","apps.api.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
