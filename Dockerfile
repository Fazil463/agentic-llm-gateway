FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy project metadata and source, then install from pyproject.toml
COPY pyproject.toml .
COPY src ./src
RUN pip install --no-cache-dir .

# Run as non-root user
RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

# Exec-form CMD ensures graceful shutdown of FastAPI lifespan pool
CMD ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "8000"]