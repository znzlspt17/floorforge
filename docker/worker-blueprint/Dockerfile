# syntax=docker/dockerfile:1.7
# Blueprint Worker: CPU 기반 도면 인식 파이프라인
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Seoul \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

RUN apt-get update && apt-get install -y --no-install-recommends \
        tzdata curl ca-certificates libpq5 \
        # opencv 의존성
        libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 \
        # pdf2image (poppler)
        poppler-utils \
        # PaddleOCR 의존성
        libgomp1 \
        # tesseract OCR (scale_factor 추출)
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-kor \
    && ln -sf /usr/share/zoneinfo/Asia/Seoul /etc/localtime \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock .python-version /app/
RUN uv sync --frozen --no-install-project

COPY . /app

CMD ["uv", "run", "rq", "worker", "runs:blueprint", "--url", "${REDIS_URL}"]
