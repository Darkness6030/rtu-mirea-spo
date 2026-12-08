FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 XDG_CACHE_HOME=/app/state/cache
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 10001 --create-home app \
    && install -d -o app -g app -m 0700 /app/state

COPY backend/ ./backend/
COPY frontend/ ./frontend/
USER app

CMD ["python", "-m", "backend.docker_start"]
