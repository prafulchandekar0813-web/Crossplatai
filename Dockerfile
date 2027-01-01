# LLM Agent workbench with Chromium (screens are looked at and photographed by the assistant: app_look / app_see).
#   docker build -t llm-agent .
#   docker run -p 8080:8080 -v llm-agent-data:/data -e PORT=8080 llm-agent
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DATA_DIR=/data WORKSPACE_DIR=/data/workspace CONFIG_PATH=/data/config.json PORT=8080

RUN apt-get update && apt-get install -y --no-install-recommends bash git ca-certificates curl libatomic1 bubblewrap \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY . .
RUN useradd -m -u 10001 app && mkdir -p /data && chown -R app:app /data /app
USER app
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD curl -fsS http://127.0.0.1:${PORT}/api/health || exit 1
CMD ["python", "server.py"]
