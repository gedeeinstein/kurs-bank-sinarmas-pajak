# Untuk pengembangan lokal (lihat DEVELOPMENT.md). Server produksi memakai systemd (README.md).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    KURS_DB=/data/kurs.db \
    KURS_CACHE_DIR=/data/cache

WORKDIR /app

COPY requirements.txt requirements-postgres.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-postgres.txt

COPY kurs.py kurs_api.py migrate_sqlite_to_postgres.py index.html docs.html ./
COPY assets ./assets

# jalan sebagai user biasa; /data menyimpan database SQLite dan cache
RUN useradd --create-home --uid 10001 app && mkdir /data && chown app /data
USER app

EXPOSE 8000

# "serve" mengambil data saat mulai, lalu otomatis tiap 3 jam (tidak perlu cron)
CMD ["python", "kurs_api.py", "serve", "--host", "0.0.0.0", "--port", "8000"]
