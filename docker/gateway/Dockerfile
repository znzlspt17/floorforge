# syntax=docker/dockerfile:1.7
# Gateway: FastAPI only (no torch). Lightweight Python image.
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Seoul \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

RUN apt-get update && apt-get install -y --no-install-recommends \
        tzdata curl ca-certificates libpq5 \
    && ln -sf /usr/share/zoneinfo/Asia/Seoul /etc/localtime \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app

# Dependencies first for layer caching
COPY pyproject.toml uv.lock .python-version /app/
RUN uv sync --frozen --no-install-project

# App code
COPY . /app

EXPOSE 8000

# Default cmd; compose can override for worker / migration
CMD ["uv", "run", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
