FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir .

COPY backend/app ./backend/app
COPY demo_services ./demo_services
COPY streamlit_app ./streamlit_app

ENV PYTHONPATH=/app/backend:/app
EXPOSE 8005

CMD ["sh", "-c", "python -m app.db.migrate && python -m app.db.seed && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8005}"]
