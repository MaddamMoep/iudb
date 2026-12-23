# --- Build: compile dependencies into wheels (mysqlclient needs a compiler) -------------------------
FROM python:3.13-slim AS build
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY pyproject.toml README.md ./
RUN pip wheel --no-cache-dir --wheel-dir /wheels ".[postgres,mysql]"

# --- Runtime ----------------------------------------------------------------------------------------
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    IUDB_DATA_DIR=/data \
    IUDB_STATIC_ROOT=/app/staticfiles
RUN apt-get update \
 && apt-get install -y --no-install-recommends libmariadb3 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 1000 --home-dir /app --shell /usr/sbin/nologin iudb \
 && mkdir -p /data && chown iudb /data
WORKDIR /app
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/* && rm -rf /wheels
COPY . .
# gunicorn >= 27 puts its control socket in $HOME/.gunicorn; /app itself stays read-only for iudb.
RUN chmod +x docker/entrypoint.sh \
 && IUDB_SECRET_KEY=nur-fuer-collectstatic python manage.py collectstatic --noinput \
 && chown -R iudb /app/staticfiles \
 && install -d -o iudb -m 700 /app/.gunicorn
# Git commit for the footer and iudb_info: "IUDB_COMMIT=$(git rev-parse --short HEAD) docker compose
# up -d --build". Set late, so a new commit does not rebuild the layers above.
ARG IUDB_COMMIT=""
ENV IUDB_COMMIT=$IUDB_COMMIT
USER iudb
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/healthz', headers={'Host': 'localhost'}))" || exit 1
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-"]

# --- Test: runtime plus pytest, for compose.test.yaml (docker build --target test) -----------------
FROM runtime AS test
USER root
RUN pip install --no-cache-dir ".[dev]"
USER iudb
ENV PYTEST_ADDOPTS="-p no:cacheprovider"
ENTRYPOINT []
CMD ["pytest"]

# --- Default target: the runtime image ---------------------------------------------------------------
FROM runtime
