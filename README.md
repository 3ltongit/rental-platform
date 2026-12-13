# Rental – platformë për makina me qera

FastAPI + PostgreSQL + HTMX. Një bazë kodi, e instaluar veçmas te çdo klient.

## Zhvillimi lokal

```bash
uv sync                              # instalon varësitë + dev
cp .env.example .env                 # dhe vendos RENTAL_DATABASE_URL lokale
uv run alembic upgrade head
uv run uvicorn --factory rental.main:create_app --reload
```

- Faqja: http://localhost:8000/makinat
- API docs: http://localhost:8000/api/docs
- Endpoint-et e shkrimit (p.sh. `POST /api/v1/cars`) kërkojnë header-in
  `X-API-Key: <RENTAL_ADMIN_API_KEY>`.

## Paneli i adminit

`/admin`, me llogari për çdo punonjës. S'ka regjistrim publik: llogaritë krijohen nga terminali
(fjalëkalimi kërkohet pa u shfaqur, të paktën 10 shenja):

```bash
uv run python -m rental.cli create-staff arta@kompania.al "Arta Hoxha"
uv run python -m rental.cli set-password arta@kompania.al   # mbyll edhe sesionet e tjera
# Te klienti: docker compose exec app python -m rental.cli create-staff ...
```

Çdo veprim mbi një rezervim (nga paneli, API-ja ose sistemi) ruhet në historinë e tij me emrin
e atij që e bëri.

## Kontrollet

```bash
uv run ruff check . && uv run ruff format .
uv run mypy src
uv run pytest
```

Testet `db` (te `tests/db/`) kërkojnë PostgreSQL me `btree_gist` dhe anashkalohen
nëse s'është vendosur `RENTAL_TEST_DATABASE_URL`. Në CI ekzekutohen gjithmonë.
Lokalisht, me një databazë **vetëm për teste** (tabelat fshihen para çdo testi):

```bash
docker run -d --name rental-test-db -p 5433:5432 \
  -e POSTGRES_USER=rental -e POSTGRES_PASSWORD=rental -e POSTGRES_DB=rental_test postgres:17
RENTAL_TEST_DATABASE_URL=postgresql+asyncpg://rental:rental@localhost:5433/rental_test uv run pytest
```

## Migrimet

```bash
uv run alembic revision --autogenerate -m "pershkrimi"
uv run alembic upgrade head
```

## Klient i ri

1. Te serveri i klientit kopjo `deploy/docker-compose.yml` dhe `deploy/Caddyfile`.
2. Krijo `.env` nga `.env.example` (emri, domeni, fjalëkalimet, çelësat, versioni i image-it).
3. Krijo `branding/static/` me `logo.svg` dhe `theme.css`
   (opsionale: `branding/templates/` për faqe të personalizuara).
4. `docker compose up -d`
5. Llogaria e parë e stafit: `docker compose exec app python -m rental.cli create-staff <email> "<emri>"`

Përditësimi: ndrysho `RENTAL_IMAGE` te versioni i ri, pastaj
`docker compose pull && docker compose up -d`.
