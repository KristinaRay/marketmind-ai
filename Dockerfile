FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY app ./app
COPY ui ./ui
COPY static ./static

COPY .claude ./.claude

RUN pip install --no-cache-dir -e ".[ui,postgres]"

EXPOSE 8000 8501
