# Mbarë Rent: kiti i markës

Klient i **sajuar** për demonstrimin e platformës. Emri, logoja dhe ngjyrat janë origjinale;
kontaktet, NIPT-i dhe domeni janë vende-mbajtëse. Para përdorimit të vërtetë: kontrollo që emri
s'është i regjistruar në QKB dhe që domeni `mbarerent.al` është i lirë.

## Ideja

**Mbarë** vjen nga uruesi që i thuhet kujtdo që niset për rrugë: *"Udhë të mbarë!"*. Është
i ngrohtë, shqiptar dhe mbahet mend lehtë. Marka premton pikërisht atë: një nisje pa
shqetësime, që nga momenti kur zbret në Rinas.

- **Slogani:** "Udhë të mbarë, që nga Rinasi." (EN: "Have a good trip, right from Tirana
  Airport.")
- **Zëri:** i afërt dhe i qartë, me "ju". Premtime konkrete (çmim i plotë që në fillim,
  pagesë në marrje), jo superlativa. Fjalia e fundit e një emaili mund të jetë "Udhë të mbarë!".

## Logoja

Shenja: rruga që shkon drejt diellit që lind (e njëjta skenë si kopertina e faqes). Fjala
"mbarë" me shkronjat Outfit Bold, dy pikat e **ë**-së në portokalli: "dielli" i shenjës.

| Skedari | Ku përdoret |
|---|---|
| `branding/static/logo.svg` | Koka e faqes, dokumentet, çdo sfond i çelët |
| `branding/static/logo-white.svg` | Sfonde të errëta (blu deti, foto) |
| `branding/static/favicon.svg` | Ikona e skedës, avatari në rrjete sociale |
| `branding/static/apple-touch-icon.png` | Ikona kur faqja shtohet në ekranin e telefonit (180×180) |
| `branding/static/og-image.png` | Imazhi kur lidhja ndahet në Facebook, WhatsApp etj. (1200×630) |

Shkronjat e logos janë vizatuar si forma (path), ndaj logoja duket njësoj në çdo pajisje.
Mos e ndrysho ngjyrën e pikave të ë-së dhe lër hapësirë të lirë rreth logos sa lartësia e "m".

## Ngjyrat

| Emri | Hex | Përdorimi | Kontrasti |
|---|---|---|---|
| Blu deti | `#0E4D64` | Ngjyra kryesore: butonat, lidhjet, logoja | Tekst i bardhë mbi të: 9.3:1 |
| Portokalli i perëndimit | `#F28C28` | Dielli, pikat e ë-së, theksi | Dekor, jo për tekst të vogël |
| Portokalli i tekstit | `#E0701B` | "rent" te logoja | 3.2:1 mbi të bardhë: vetëm tekst i madh |
| Portokalli i çelët | `#F6A04D` | Theksi i titullit mbi sfond të errët | 4.4:1 mbi blu deti |
| Rërë | `#FBF8F3` | Sfondi i faqes | Blu deti mbi të: 8.8:1 |

## Shkronjat

- **Outfit** (titujt dhe logoja) dhe **Manrope** (teksti), të dyja me licencë SIL Open Font
  License 1.1 (te `branding/static/fonts/`, bashkë me licencat).
- Të reduktuara në shkronjat latine (përfshirë ë, ç dhe €) dhe të shërbyera nga vetë faqja:
  pa Google Fonts, pa kërkesa te palë të treta (s'ndikon te politika e cookies).

## Instalimi

1. Kopjo `branding/` pranë `docker-compose.yml` te serveri i klientit.
2. Krijo `.env` nga `.env.example` i projektit dhe zëvendëso vlerat me ato te `env.client`.
   Gjenero sekretet (`RENTAL_ADMIN_API_KEY`, `RENTAL_SECRET_KEY`, `POSTGRES_PASSWORD`).
3. `docker compose up -d`, pastaj krijo superuserin e parë (README i projektit).

Lokalisht, për ta parë: `RENTAL_BRANDING_DIR=clients/mbare/branding` dhe vlerat e
`env.client` te `.env`.

## Para hapjes (lista)

- [ ] Emri i lirë në QKB; NIPT-i te `RENTAL_LEGAL_NAME`.
- [ ] Domeni dhe emailet (`info@`, `rezervime@`) me SPF/DKIM te ofruesi SMTP.
- [ ] Telefoni dhe WhatsApp-i i vërtetë; adresa e zyrës/pikës në Rinas; orari.
- [ ] Profilet në Facebook, Instagram dhe TikTok (`mbarerent`) të krijuara, ose lidhjet e sakta te `.env`.
- [ ] Kushtet e qerasë (`/kushtet-e-qerase`) dhe pyetjet e shpeshta të kontrolluara me klientin.
- [ ] Politika e privatësisë e kontrolluar nga një jurist; afati i ruajtjes i konfirmuar.
- [ ] Foto të vërteta të autoveturave (të paktën 3 për secilën) dhe pikat e marrjes në panel.
- [ ] Opsionale: `branding/static/cover.jpg` (foto e vërtetë për kopertinën, ~2400×1000).
- [ ] Profili në Google Business me logon (`favicon.svg` si avatar) dhe `og-image.png`.
