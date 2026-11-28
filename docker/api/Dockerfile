# Imagen de la API (y de la evaluación). Sin datos ni credenciales: se montan/inyectan al correr.
FROM python:3.12.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PIP_NO_CACHE_DIR=1     PYTHONPATH=/app/src:/app

RUN useradd --create-home --uid 1000 app
WORKDIR /app
COPY docker/api/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

COPY src/ /app/src/
COPY tests/ /app/tests/
COPY evaluacion/ /app/evaluacion/
COPY pyproject.toml /app/

USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5   CMD python -c "import urllib.request; urllib.request.urlopen(\"http://localhost:8000/health\", timeout=4)"
CMD ["uvicorn", "novadistribuidora.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
