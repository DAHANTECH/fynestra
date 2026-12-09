FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FYNESTRA_DATA_DIR=/var/lib/fynestra \
    DATEV_DATA_ROOT=/var/lib/fynestra/datev

WORKDIR /opt/fynestra/apps/api
COPY apps/api/pyproject.toml ./
COPY apps/api/app ./app
COPY apps/api/migrations ./migrations
COPY apps/api/scripts ./scripts
RUN pip install --no-cache-dir . \
    && groupadd --system fynestra \
    && useradd --system --gid fynestra --home-dir /var/lib/fynestra fynestra \
    && mkdir -p /var/lib/fynestra/datev \
    && chown -R fynestra:fynestra /var/lib/fynestra

COPY scripts/seed-demo.py /opt/fynestra/scripts/seed-demo.py
COPY data/demo/seed_v2.sql /opt/fynestra/data/demo/seed_v2.sql

USER fynestra
EXPOSE 8001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
