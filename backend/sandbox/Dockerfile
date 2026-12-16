FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

RUN useradd --create-home --uid 10001 sandbox \
    && pip install --no-cache-dir --disable-pip-version-check pytest

WORKDIR /workspace
USER 10001:10001
ENTRYPOINT ["python"]
