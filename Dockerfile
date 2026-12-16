
# Copy Docker CLI from the official Docker CLI image
FROM docker:cli AS dockercli

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    HF_HOME=/app/data/huggingface \
    TOKENIZERS_PARALLELISM=false

WORKDIR /app

# Install Git and create application user
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 patchpilot

# Copy Docker CLI (no Docker daemon required inside the worker)
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker

# Trust repositories mounted under the repository directory
RUN git config --system --add safe.directory '/app/data/repositories/*'

COPY requirements.txt .

# Install CPU-only PyTorch
RUN pip install --no-cache-dir \
    --index-url https://download.pytorch.org/whl/cpu \
    "torch==2.7.1"

# Install remaining dependencies
RUN pip install --no-cache-dir \
    --disable-pip-version-check \
    --timeout=300 \
    --retries=10 \
    --index-url https://pypi.org/simple \
    -r requirements.txt

# Application code
COPY backend ./backend
COPY alembic ./alembic
COPY alembic.ini .

# Root-level files required by deployment and QA tests
COPY Dockerfile ./Dockerfile
COPY docker-compose.yml ./docker-compose.yml
COPY README.md ./README.md
COPY .gitignore ./.gitignore
COPY .dockerignore ./.dockerignore

# Project documentation required by QA tests
COPY docs ./docs

# Runtime data directory and permissions
RUN mkdir -p /app/data \
    && chown -R patchpilot:patchpilot /app

USER patchpilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
