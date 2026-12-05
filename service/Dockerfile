FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

COPY pyproject.toml LICENSE DATA_LICENSE.md README.md ./
COPY src ./src
COPY service/app ./app

RUN pip install --no-cache-dir ".[service]" \
    && useradd --create-home --shell /usr/sbin/nologin cnh \
    && chown -R cnh:cnh /srv

USER cnh
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
