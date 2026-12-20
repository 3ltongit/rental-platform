FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# 1) Vetëm varësitë (cache-ohen nëse pyproject/uv.lock nuk ndryshojnë)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 2) Kodi
COPY README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
RUN uv sync --frozen --no-dev

RUN useradd --create-home app \
    && mkdir -p /app/media && chown app /app/media
USER app

EXPOSE 8000
# Migrimet ekzekutohen në çdo nisje; pastaj nis serveri.
# --workers 1: kufizimet e rezervimeve dhe të hyrjeve në panel mbahen në memorien e procesit
# (core/ratelimit.py); me më shumë procese çdo njëri do të kishte numëruesin e vet.
# Header-at e proxy-t besohen vetëm nga FORWARDED_ALLOW_IPS (parazgjedhje 127.0.0.1;
# docker-compose.yml e vendos te IP-ja e Caddy-t).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn --factory rental.main:create_app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers"]
