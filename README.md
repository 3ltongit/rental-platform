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
- API docs: http://localhost:8000/api/docs (vetëm jashtë prodhimit; me
  `RENTAL_ENVIRONMENT=prod` `/api/docs` dhe `/api/openapi.json` s'shërbehen)
- Endpoint-et e shkrimit (p.sh. `POST /api/v1/cars`) kërkojnë header-in
  `X-API-Key: <RENTAL_ADMIN_API_KEY>`.
- `POST /api/v1/bookings` është publik (burimi: `app`). Me `X-API-Key` mund të jepet
  `"source": "phone"` / `"office"` dhe s'ka kufizim kërkesash.

## Zbritja për qera të gjata

`RENTAL_LONG_RENTAL_DISCOUNT_PERCENT` (10) nga `RENTAL_LONG_RENTAL_DISCOUNT_MIN_DAYS` (7) ditë e
lart; 0 = pa zbritje. Faqja e shfaq sipas këtyre vlerave. Rregulli ngrihet te çdo rezervim
(si çmimi ditor): kur stafi ndryshon datat, zbatohet rregulli i rezervimit, jo ai aktual.

## Kufijtë e rezervimeve online

- Deri në `RENTAL_MAX_RENTAL_DAYS` (90) ditë qera dhe `RENTAL_MAX_BOOKING_ADVANCE_DAYS` (365)
  ditë përpara; më shumë bëhet me zyrën (API me çelës ose paneli).
- Të shumtën `RENTAL_BOOKING_RATE_LIMIT` (10) rezervime të reja në orë nga e njëjta IP
  (në memorie). Vendi zihet para krijimit dhe lirohet kur krijimi dështon, ndaj kërkesat
  paralele s'e kalojnë kufirin dhe numërohen vetëm rezervimet e krijuara.

- **Proof-of-work** (`core/pow.py`, `static/js/pow.js`): shfletuesi zgjidh një sfidë të
  vogël SHA-256 ndërsa klienti plotëson formularin (rreth 1–2 s, s'ndihet). Pa palë të
  treta dhe pa cookies; një zgjidhje vlen për një rezervim dhe skadon pas 2 orësh. Për një bot
  çdo rezervim kushton CPU. Vështirësia: `RENTAL_BOOKING_POW_MAX_NUMBER` (50000; 0 = fikur).
  Klientët e API-së pa çelës marrin sfidën te `GET /api/v1/bookings/challenge` dhe e dërgojnë
  zgjidhjen te header-i `X-Booking-Proof`; stafi me `X-API-Key` s'ka sfidë.
- Të shumtën 2 rezervime publike njëherësh në pritje për të njëjtin email ose telefon. Pasi
  stafi konfirmon njërin, klienti mund të rezervojë sërish.

**Një proces i vetëm.** Ky kufi dhe ai i hyrjeve në panel mbahen në memorien e procesit:
image-i nis uvicorn me `--workers 1` dhe çdo klient ka një server. Mos e nis me më shumë
procese ose replika pa kaluar te një kufizues i përbashkët (p.sh. Redis): përndryshe kufiri
shumëzohet me numrin e proceseve. Pas çdo rinisjeje numëruesit nisin nga zero.
- Dorëzimi, kthimi dhe ndërrimi s'regjistrohen dot në të ardhmen (tolerancë 5 min).
- Një qera aktive që ka kaluar orën e kthimit e mban makinën të zënë derisa të regjistrohet
  kthimi: makina s'shfaqet e lirë dhe s'rezervohet.

## Gjuhët e faqes

Faqja publike është shqip (`/makinat`) dhe anglisht (`/en/makinat`); paneli mbetet shqip.

- Tekstet e faqes: burimi është shqipja te shabllonet (`{{ _("Makinat") }}`); përkthimet janë te
  `src/rental/web/locales/en.json`. Një klient mund të ndryshojë çdo tekst (p.sh. sloganin) me
  `branding/locales/en.json`, pa prekur kodin.
- Teksti nga databaza (emrat, përshkrimet) shkruhet në panel për secilën gjuhë; kur mungon
  anglishtja, shfaqet shqipja.
- Testi `tests/unit/test_translations.py` dështon nëse një tekst i ri i faqes s'ka përkthim.
- Gjuhë e tretë (p.sh. italisht): `RENTAL_SITE_LANGUAGES='["sq","en","it"]'`, `RENTAL_CONTENT_LANGUAGES`
  njësoj, dhe `locales/it.json`.

## Emailet

- Klientit, në gjuhën e tij: rezervimi u regjistrua, u konfirmua, u anulua (edhe me skadim).
- Stafit (`RENTAL_STAFF_NOTIFY_EMAILS`): rezervim i ri, me lidhje te paneli.
- Emaili ruhet në kutinë dalëse (`outbound_emails`) në të njëjtin transaksion me rezervimin dhe
  dërgohet në sfond çdo 15 s; kur serveri SMTP s'përgjigjet provohet sërish (1 min ... 6 orë),
  pastaj shënohet "Dështoi". Paneli tregon statusin te çdo rezervim.
- Zhvillim: `RENTAL_EMAIL_BACKEND=console` (default) i shkruan emailet në log pa i dërguar.
  Me `RENTAL_ENVIRONMENT=prod` aplikacioni s'niset pa `smtp`, `RENTAL_SMTP_HOST` dhe
  `RENTAL_EMAIL_FROM`, as kur `RENTAL_ADMIN_API_KEY`/`RENTAL_SECRET_KEY` janë më të shkurtër
  se 32 shkronja ose kanë ende vlerën e `.env.example`.
- Shabllonet: `web/templates/emails/` (përkthehen si faqja), `admin/emails/` (stafi, shqip).

## Paneli i adminit

`/admin`, me llogari për çdo punonjës. Dy role:

- **Superuser:** bën gjithçka: krijon dhe menaxhon stafin (faqja "Stafi"), flotën dhe çdo rezervim.
- **Përdorues:** sheh të gjitha rezervimet, por vepron vetëm mbi ato që ka marrë në menaxhim
  ("Merre në menaxhim"). Një rezervim i marrë s'mund ta marrë dot dikush tjetër; superuseri
  mund ta caktojë te kushdo.

Hyrja bllokohet për 15 minuta pas 5 provash të gabuara për të njëjtin email nga e njëjta IP,
20 provash nga një IP (çdo email) ose 50 provash për një email (nga çdo IP). Kështu një
i huaj s'e mban dot pronarin jashtë panelit me disa prova nga një adresë tjetër. Çdo provë
numërohet para kontrollit të fjalëkalimit, ndaj provat paralele s'e kalojnë kufirin; Argon2
ekzekutohet jashtë event loop-it (të shumtën 2 njëherësh), që provat të mos e ngrijnë faqen.

"Dil" e anulon sesionin edhe në pajisjet e tjera: një cookie e kopjuar s'vlen më pas daljes.

Superuseri i parë krijohet nga terminali (fjalëkalimi kërkohet pa u shfaqur, të paktën 10 shenja);
të tjerët i krijon ai nga paneli:

```bash
uv run python -m rental.cli create-staff pronari@kompania.al "Pronari" --superuser
uv run python -m rental.cli make-superuser arta@kompania.al   # ngre një llogari ekzistuese
uv run python -m rental.cli set-password arta@kompania.al     # mbyll edhe sesionet e tjera
# Te klienti: docker compose exec app python -m rental.cli create-staff ... --superuser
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

1. Te serveri i klientit kopjo `deploy/docker-compose.yml`, `deploy/Caddyfile` dhe `deploy/backup.sh`.
2. Krijo `.env` nga `.env.example` (emri, domeni, fjalëkalimet, çelësat, versioni i image-it).
3. Krijo `branding/static/` me `logo.svg` dhe `theme.css`
   (opsionale: `cover.jpg`/`.webp` për kopertinën e faqes kryesore, rreth 2400×1000 px; pa të
   shfaqet një ilustrim në ngjyrat e `theme.css`; `branding/templates/` për faqe të personalizuara).
   Te `theme.css` mjafton `--color-primary` (dhe opsionalisht `--font-family`). Për një ngjyrë
   të çelët (p.sh. të verdhë) vendos edhe `--color-on-primary: #1b1b1b`, që teksti mbi
   butonat të lexohet; lidhjet dhe etiketat errësohen vetë (`--primary-ink`). Opsionale:
   `--color-accent` (theksi i titullit të kopertinës), `favicon.svg`, `apple-touch-icon.png`
   (180×180) dhe `og-image.png` (1200×630, kur lidhja ndahet në rrjete sociale); pa to
   përdoren ikona e përgjithshme dhe kopertina. Shembull i plotë: `clients/mbare/` (logo,
   fonte, ngjyra, `env.client` dhe udhëzuesi i markës).
4. `docker compose up -d`
5. Superuseri i parë: `docker compose exec app python -m rental.cli create-staff <email> "<emri>" --superuser`

Kontrolli: `docker compose ps` tregon `app` si `unhealthy` kur `/health/ready` dështon
(databaza s'përgjigjet). `/health` tregon vetëm që procesi punon.

Proxy-t: aplikacioni beson `X-Forwarded-For` vetëm nga Caddy, që ka IP fikse në rrjetin e
Compose (`172.29.53.10` te `172.29.53.0/24`). Nëse ky nënrrjet përplaset me diçka në server,
vendos te `.env` `RENTAL_SUBNET` dhe `RENTAL_PROXY_IP` (brenda nënrrjetit).

Përditësimi: bëj një kopje (`docker compose exec backup sh /backup.sh`), ndrysho
`RENTAL_IMAGE` te versioni i ri, pastaj `docker compose pull && docker compose up -d`.

## Backup-et

Shërbimi `backup` (te `docker-compose.yml`) bën çdo 24 orë, dhe në çdo nisje, një kopje të
databazës (`db-<data>.dump`, `pg_dump` format custom) dhe të fotove (`media-<data>.tar.gz`)
te `backups/` pranë `docker-compose.yml`. Mbahen `BACKUP_KEEP_DAYS` ditë (14).

- **Kopje e plotë:** databaza dhe fotot me të njëjtën datë. Të dyja kontrollohen
  (`pg_restore --list`, `tar -t`) dhe vetëm atëherë shënohen te `backups/.last-complete`;
  kur një hap dështon, gjysmë-kopja fshihet dhe provohet sërish pas një ore.
- **Kontrolli:** `docker compose ps` tregon `backup` si `unhealthy` kur kopja e fundit e
  plotë është më e vjetër se 26 orë; `docker compose logs backup` tregon çdo kopje ose gabim.
- **Kopje tani** (p.sh. para një përditësimi): `docker compose exec backup sh /backup.sh`
- **Jashtë serverit, të enkriptuara:** kopjet në të njëjtin disk s'mbrojnë nga humbja e
  serverit. Ato përmbajnë të dhëna personale (shih më poshtë), ndaj dërgoji diku tjetër
  vetëm të enkriptuara, p.sh. me një remote `rclone crypt`:
  `rclone sync backups/ emri-klientit-crypt:` nga cron-i i serverit. Fjalëkalimi i
  enkriptimit ruhet jashtë serverit (pa të kopjet s'rikthehen).
- **Prova e rikthimit:** të paktën një herë në 3 muaj, rikthe kopjen e fundit në një
  server/databazë prove me hapat më poshtë dhe hap panelin. Një kopje e paprovuar s'është kopje.

Rikthimi (zëvendëson të dhënat aktuale; `KOPJA` = data në emrin e skedarit):

```bash
docker compose stop app
docker compose exec db dropdb -U rental rental
docker compose exec db createdb -U rental rental
docker compose exec -T db pg_restore -U rental -d rental --no-owner < backups/db-KOPJA.dump
docker compose run --rm --no-deps -v "$PWD/backups:/backups" --entrypoint sh app \
  -c "tar -xzf /backups/media-KOPJA.tar.gz -C /app/media"
docker compose start app
```

## Të dhënat personale

Për çdo rezervim ruhen të dhënat e klientit dhe të shoferit: emri, emaili, telefoni,
datëlindja, numri i patentës dhe shënimet. Për to:

- **Aksesi:** vetëm stafi me llogari në panel dhe integrimet me `RENTAL_ADMIN_API_KEY`.
  Mbyll llogaritë e punonjësve që largohen dhe mos e ndaj çelësin API.
- **Kopjet:** mbahen `BACKUP_KEEP_DAYS` ditë në server; jashtë serverit vetëm të
  enkriptuara (shih "Backup-et").
- **Afati i ruajtjes:** `RENTAL_DATA_RETENTION_DAYS` (`.env.example`: 1095 = 3 vjet; 0 =
  asnjëherë). Çdo kompani e konfirmon afatin sipas ligjit për mbrojtjen e të dhënave
  personale dhe detyrimeve të veta kontabël.

Anonimizimi bëhet vetë një herë në nisje dhe pastaj çdo 24 orë
(`modules/bookings/retention.py`):

- **Rezervimet** e përfunduara ose të anuluara, kur kanë kaluar afatin nga kthimi/anulimi:
  emri, telefoni, të dhënat e shoferit, numri i fluturimit, shënimet dhe arsyeja e anulimit
  fshihen (datëlindja dhe data e patentës bëhen `1900-01-01`). Emailet e tyre fshihen.
  Mbeten datat, makina, çmimet, km/karburanti dhe historia e stafit, për kontabilitetin dhe
  statistikat. Historia shënon "Të dhënat personale u fshinë". Rezervimet e hapura s'preken.
- **Klientët** pa asnjë rezervim me të dhëna: emaili bëhet `anonim-<id>@anonim.invalid`,
  emri "Anonim", fshihen telefoni dhe shënimet. Nëse personi rezervon sërish, krijohet një
  klient i ri. Edhe klientët në **listën e zezë** anonimizohen (dhe dalin nga lista), përveç
  kur `RENTAL_BLACKLIST_RETENTION_DAYS` është më i gjatë se afati i përgjithshëm: atëherë
  mbahen aq ditë nga qeraja e tyre e fundit, dhe politika e privatësisë e përmend vetë.
- **S'kthehet mbrapsht.** Kopjet (backup) e mbajnë të dhënën edhe `BACKUP_KEEP_DAYS` ditë.

Para aktivizimit te një klient me histori, shiko sa do të preken; mund të anonimizosh edhe
menjëherë, pa pritur detyrën ditore:

```bash
docker compose exec app python -m rental.cli anonymize --dry-run
docker compose exec app python -m rental.cli anonymize            # --days N për afat tjetër
```

## Koka, fundi dhe faqet informuese

- **Koka:** Autoveturat, Pyetje të shpeshta, Kontakt, telefoni dhe gjuha; në telefon lidhjet
  hapen me butonin e menysë (`static/js/site.js`; pa JavaScript mbeten të dukshme).
- **Fundi:** logoja e bardhë (`branding/static/logo-white.svg`, përndryshe emri), slogani,
  rrjetet sociale, lidhjet, kontaktet me orarin dhe emri ligjor.
- **Faqet:** `/kontakt` (kontaktet, orari dhe pikat e marrjes nga paneli),
  `/pyetje-te-shpeshta` (me të dhëna të strukturuara FAQPage) dhe `/kushtet-e-qerase`.
  Tekstet e pyetjeve dhe të kushteve ndjekin konfigurimin (zbritja, afati i konfirmimit,
  kufijtë e rezervimit) dhe janë te `web/templates/pages/<faqja>.<gjuha>.html`; një klient i
  zëvendëson me `branding/templates/pages/...`. Kushtet janë shabllon i përgjithshëm:
  **kontrollojini me klientin dhe një jurist**.
- **Konfigurimi:** `RENTAL_OPENING_HOURS` (+ `_EN`) dhe `RENTAL_SOCIAL_FACEBOOK`,
  `_INSTAGRAM`, `_TIKTOK`, `_YOUTUBE` (lidhje `https://`; bosh = s'shfaqet).
- Faqja kryesore ka të dhënat e biznesit për motorët e kërkimit (schema.org `AutoRental`):
  emri, logoja, kontaktet dhe rrjetet sociale.

## Politika e privatësisë dhe cookies

- **`/privatesia`** (dhe `/en/privatesia`), me lidhje në fund të çdo faqeje dhe te formulari i
  rezervimit. Teksti (`web/templates/privacy/policy.<gjuha>.html`) plotësohet vetë nga `.env`:
  `RENTAL_LEGAL_NAME`, kontaktet dhe `RENTAL_DATA_RETENTION_DAYS`. Është shabllon i
  përgjithshëm: **kontrollojeni me një jurist** para se të hapet faqja e klientit. Për një tekst
  tjetër: `branding/templates/privacy/policy.sq.html` (dhe `.en.html`). Shërbimet e jashtme
  (p.sh. Google Analytics, me ofruesin dhe cookies) listohen te
  `branding/templates/privacy/services.<gjuha>.html`, që shfaqet te seksioni "Cookies".
- **Cookies:** faqja publike s'vendos asnjë cookie dhe s'ngarkon asgjë nga jashtë, ndaj
  s'ka banner. Paneli ka vetëm cookie-n e sesionit (e domosdoshme).
- **Skriptet opsionale të klientit** (analitika, chat, harta) shkruhen te
  `branding/templates/partials/consent_scripts.html`, të bllokuara me kategorinë
  (`functional`, `analytics` ose `marketing`):

  ```html
  <script type="text/plain" data-consent="analytics" src="https://..."></script>
  <script type="text/plain" data-consent="analytics">/* kod inline */</script>
  <template data-consent="functional"><iframe src="https://maps..."></iframe></template>
  ```

  Kur ky skedar ekziston, shfaqet banner-i i pëlqimit (vetëm me kategoritë që përdoren) dhe
  lidhja "Preferencat e cookies" në fund të faqes. "Vetëm të domosdoshmet" dhe "Prano të
  gjitha" kanë të njëjtën peshë. Skriptet ngarkohen vetëm pas pëlqimit; zgjedhja ruhet 6 muaj
  te `cookie_consent`. Kur pëlqimi tërhiqet, fshihen cookies e shërbimeve dhe faqja
  rifreskohet. Për ta pyetur sërish çdo vizitor (p.sh. pas shtimit të një shërbimi të ri),
  rrit `VERSION` te `static/js/consent.js`.

## Faqja publike: SEO dhe cache

- `/robots.txt` dhe `/sitemap.xml` (çdo faqe publike në çdo gjuhë, me `hreflang`) krijohen
  vetë nga `RENTAL_SITE_URL`.
- CSS/JS/ikonat lidhen me `?v=<hash>` dhe ruhen një vit në shfletues; kur ndryshon skedari
  ndryshon URL-ja. Fotot e ngarkuara (emra uuid) gjithashtu.
- Header-a sigurie në çdo përgjigje (`X-Content-Type-Options`, `Referrer-Policy`,
  `X-Frame-Options`, `Permissions-Policy`). Pa CSP, që shabllonet e klientit të mund të
  shtojnë skripte (analitika, chat).

## Metrikat

Në memorien e procesit (nisin nga zero pas çdo rinisjeje), plus radha e emaileve nga
databaza:

- **Paneli → Sistemi** (`/admin/sistemi`, vetëm superuseri): emailet e dështuara dhe të
  dërguara në 24 orët e fundit, emailet në pritje (sa po riprovohen dhe sa vonohet më i
  vjetri), gjendja e detyrave në sfond (suksesi i fundit, dështimet, gabimi i fundit) dhe
  rrugët më të ngadalta (mesatarja, p95, gabimet 5xx).
- **`/metrics`** në formatin e Prometheus, me `Authorization: Bearer <RENTAL_METRICS_TOKEN>`,
  për një sistem monitorimi. Token-i është vetëm për lexim (jo çelësi i adminit, që ndryshon
  rezervime); pa të `/metrics` s'hapet:

  ```yaml
  scrape_configs:
    - job_name: rental-emri-klientit
      scheme: https
      static_configs: [{targets: ["www.autoalba.al"]}]
      authorization: {credentials: "<RENTAL_METRICS_TOKEN>"}
  ```

  Seritë: `rental_http_request_duration_seconds` (histogram sipas metodës dhe rrugës),
  `rental_http_server_errors_total`, `rental_job_runs_total`, `rental_job_failures_total`,
  `rental_job_last_success_timestamp_seconds`, `rental_email_outbox{state}`,
  `rental_email_outbox_overdue_seconds`, `rental_email_last_day{result}`, `rental_info`.
  Alarme të dobishme: `rental_email_outbox{state="failed"}` rritet, vonesa e emaileve mbi
  15 min, ose suksesi i fundit i një detyre më i vjetër se 2 cikle.
- Kërkesat mbi 2 s shënohen edhe në log (`Kërkesë e ngadaltë: ...`).

## Log-et

`docker compose logs -f app`: kërkesat (uvicorn) dhe mesazhet e aplikacionit (emailet,
skadimi i rezervimeve, gabimet e detyrave në sfond, hyrjet e dështuara në panel). Niveli:
`RENTAL_LOG_LEVEL` (INFO). Log-et e kontejnerëve rrotullohen (5 × 10 MB për shërbim).
