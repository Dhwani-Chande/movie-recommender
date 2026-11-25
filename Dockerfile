# Recommendation inference service, served by gunicorn on port 8082.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements-serve.txt .
RUN pip install -r requirements-serve.txt

# .dockerignore keeps data, tests, results, secrets and the Model B/C artifacts out of the image.
# scripts/ and models/ are copied whole so the cold-start package and its genre catalog
# (scripts/cold_start/, models/cold_start/) are included as soon as they are in the repository.
COPY service.py wsgi.py gunicorn.conf.py ./
COPY scripts/ scripts/
COPY models/ models/

RUN useradd --system --uid 10001 recommender
USER recommender

EXPOSE 8082
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8082/health', timeout=2)"

# Exec form keeps gunicorn as PID 1, so `docker kill -s HUP` restarts its workers,
# which reload the model that MODEL_PATH points to.
CMD ["gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"]
